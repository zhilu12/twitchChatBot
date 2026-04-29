import json
import logging
import os
import signal
import socket
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional


TWITCH_IRC_HOST = "irc.chat.twitch.tv"
TWITCH_IRC_PORT = 6667
READ_BUFFER_SIZE = 4096
RECONNECT_DELAY_SECONDS = 10
SOCKET_TIMEOUT_SECONDS = 1


@dataclass
class BotConfig:
    username: str
    oauth_token: str
    channel: str
    target_usernames: dict
    response_message: str
    cooldown_file: Path
    cooldown_reset_hour: int
    cooldown_reset_minute: int

    @classmethod
    def from_env(cls) -> "BotConfig":
        load_env_file(Path(".env"))

        username = os.getenv("TWITCH_BOT_USERNAME", "").strip()
        oauth_token = os.getenv("TWITCH_BOT_OAUTH_TOKEN", "").strip()
        channel = os.getenv("TWITCH_CHANNEL", "").strip().lstrip("#")
        target_usernames = {
            name.strip().lower()
            for name in os.getenv("TWITCH_TARGET_USERNAMES", "").split(",")
            if name.strip()
        }

        response_message = os.getenv("TWITCH_RESPONSE_MESSAGE", "").strip()
        cooldown_path = os.getenv("TWITCH_COOLDOWN_FILE", "cooldown_state.json").strip()
        cooldown_reset_hour = os.getenv("TWITCH_COOLDOWN_RESET_HOUR", "0").strip()
        cooldown_reset_minute = os.getenv("TWITCH_COOLDOWN_RESET_MINUTE", "0").strip()

        missing_vars = [
            name
            for name, value in [
                ("TWITCH_BOT_USERNAME", username),
                ("TWITCH_BOT_OAUTH_TOKEN", oauth_token),
                ("TWITCH_CHANNEL", channel),
                ("TWITCH_TARGET_USERNAME", target_usernames),
                ("TWITCH_RESPONSE_MESSAGE", response_message),
            ]
            if not value
        ]
        if missing_vars:
            joined = ", ".join(missing_vars)
            raise ValueError(f"Missing required environment variables: {joined}")

        if not oauth_token.startswith("oauth:"):
            raise ValueError("TWITCH_BOT_OAUTH_TOKEN must start with 'oauth:'.")

        try:
            reset_hour = int(cooldown_reset_hour)
            reset_minute = int(cooldown_reset_minute)
        except ValueError as exc:
            raise ValueError("TWITCH_COOLDOWN_RESET_HOUR and TWITCH_COOLDOWN_RESET_MINUTE must be integers.") from exc

        if not 0 <= reset_hour <= 23:
            raise ValueError("TWITCH_COOLDOWN_RESET_HOUR must be between 0 and 23.")

        if not 0 <= reset_minute <= 59:
            raise ValueError("TWITCH_COOLDOWN_RESET_MINUTE must be between 0 and 59.")

        return cls(
            username=username,
            oauth_token=oauth_token,
            channel=channel,
            target_usernames=target_usernames,
            response_message=response_message,
            cooldown_file=Path(cooldown_path),
            cooldown_reset_hour=reset_hour,
            cooldown_reset_minute=reset_minute,
        )


class DailyCooldownStore:
    def __init__(self, path: Path, reset_hour: int, reset_minute: int) -> None:
        self.path = path
        self.reset_hour = reset_hour
        self.reset_minute = reset_minute
        self.state = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {}

        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            logging.warning("Cooldown file could not be read. Starting with a fresh state.")
            return {}

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def current_window_key(self) -> str:
        now = datetime.now()
        current_reset = now.replace(
            hour=self.reset_hour,
            minute=self.reset_minute,
            second=0,
            microsecond=0,
        )
        if now < current_reset:
            current_reset -= timedelta(days=1)
        return current_reset.isoformat()

    def already_triggered_today(self, rule_name: str) -> bool:
        return self.state.get(rule_name) == self.current_window_key()

    def mark_triggered_today(self, rule_name: str) -> None:
        self.state[rule_name] = self.current_window_key()
        self._save()


class TwitchChatBot:
    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self.cooldown_store = DailyCooldownStore(
            config.cooldown_file,
            config.cooldown_reset_hour,
            config.cooldown_reset_minute,
        )
        self.sock: Optional[socket.socket] = None
        self.should_stop = False

    def shutdown(self) -> None:
        logging.info("Shutting down bot.")
        self.should_stop = True
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def connect(self) -> None:
        logging.info("Connecting to Twitch IRC as %s", self.config.username)
        self.sock = socket.socket()
        self.sock.settimeout(SOCKET_TIMEOUT_SECONDS)
        self.sock.connect((TWITCH_IRC_HOST, TWITCH_IRC_PORT))

        self._send_raw(f"PASS {self.config.oauth_token}")
        self._send_raw(f"NICK {self.config.username}")
        self._send_raw("CAP REQ :twitch.tv/tags")
        self._send_raw(f"JOIN #{self.config.channel}")

        logging.info("Joined #%s", self.config.channel)

    def run_forever(self) -> None:
        while not self.should_stop:
            try:
                self.connect()
                self._listen_loop()
            except KeyboardInterrupt:
                self.shutdown()
                return
            except socket.timeout:
                continue
            except OSError as exc:
                if self.should_stop:
                    return
                logging.exception("Socket error: %s", exc)
                time.sleep(RECONNECT_DELAY_SECONDS)
            except Exception as exc:
                logging.exception("Bot disconnected: %s", exc)
                time.sleep(RECONNECT_DELAY_SECONDS)
            finally:
                if self.sock is not None:
                    try:
                        self.sock.close()
                    except OSError:
                        pass
                    self.sock = None

    def _listen_loop(self) -> None:
        if self.sock is None:
            raise RuntimeError("Socket is not connected.")

        buffer = ""
        while not self.should_stop:
            try:
                data = self.sock.recv(READ_BUFFER_SIZE)
            except socket.timeout:
                continue

            if not data:
                raise ConnectionError("Connection closed by Twitch.")

            buffer += data.decode("utf-8", errors="ignore")
            while "\r\n" in buffer:
                line, buffer = buffer.split("\r\n", 1)
                self._handle_line(line)

    def _handle_line(self, line: str) -> None:
        logging.debug("IRC << %s", line)

        if line.startswith("PING"):
            self._send_raw("PONG :tmi.twitch.tv")
            return

        message = self._parse_privmsg(line)
        if message is None:
            return

        sender, channel, text = message
        logging.info("[%s] %s: %s", channel, sender, text)
        self._handle_chat_message(sender=sender, channel=channel, text=text)

    def _handle_chat_message(self, sender: str, channel: str, text: str) -> None:
        rule_name = f"user:{sender.lower()}"
        if sender.lower() not in self.config.target_usernames:
            return

        if self.cooldown_store.already_triggered_today(rule_name):
            logging.info("Cooldown already used today for %s", sender)
            return
        
        self.send_chat_message(channel, sender, self.config.response_message)
        self.cooldown_store.mark_triggered_today(rule_name)
        logging.info("Sent configured response after message from %s", sender)

    def send_chat_message(self, channel: str, target: str, message: str) -> None:
        if target.lower() == "":
            outgoing_message = "" + message
        else:
            outgoing_message = target + " " + message

        self._send_raw(f"PRIVMSG #{channel} :{outgoing_message}")

    def _send_raw(self, message: str) -> None:
        if self.sock is None:
            raise RuntimeError("Socket is not connected.")
        payload = f"{message}\r\n".encode("utf-8")
        logging.debug("IRC >> %s", message)
        self.sock.send(payload)

    @staticmethod
    def _parse_privmsg(line: str) -> Optional[tuple[str, str, str]]:
        if " PRIVMSG #" not in line:
            return None

        prefix, trailing = line.split(" PRIVMSG #", 1)
        if " :" not in trailing:
            return None

        channel, text = trailing.split(" :", 1)
        prefix_section = prefix.rsplit(" ", 1)[-1]
        prefix_section = prefix_section.lstrip(":")
        if "!" not in prefix_section:
            return None

        sender = prefix_section.split("!", 1)[0]
        return sender, channel, text


def load_env_file(path: Path) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def configure_logging() -> None:
    log_level = os.getenv("TWITCH_BOT_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def main() -> int:
    configure_logging()

    try:
        config = BotConfig.from_env()
    except ValueError as exc:
        logging.error(str(exc))
        return 1

    bot = TwitchChatBot(config)

    def handle_sigint(signum, frame) -> None:
        bot.shutdown()

    signal.signal(signal.SIGINT, handle_sigint)
    bot.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
