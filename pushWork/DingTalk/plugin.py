import json
import time
import hmac
import hashlib
import base64
import urllib.parse

import requests
from ConfigRead.ConfigReader import load_config
from app_logging import get_logger
from pushWork.base import SenderPlugin, Message
from pushWork.registry import SenderRegistry


class DingTalkPlugin(SenderPlugin):
    platform_name = "DingTalk"

    def __init__(self):
        self.logger = get_logger("DingTalkPush")
        self.config = load_config().dingtalk
        self.access_token = self.config.access_token
        self.secret = self.config.secret

    def is_enabled(self) -> bool:
        return self.config.enabled

    def _calculate_sign(self) -> str:
        timestamp = str(round(time.time() * 1000))
        secret_enc = self.secret.encode("utf-8")
        string_to_sign = "{}\n{}".format(timestamp, self.secret)
        string_to_sign_enc = string_to_sign.encode("utf-8")
        hmac_code = hmac.new(
            secret_enc, string_to_sign_enc, digestmod=hashlib.sha256
        ).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
        return f"timestamp={timestamp}&sign={sign}"

    def _build_url(self) -> str:
        push_keys = self._calculate_sign()
        return (
            f"https://oapi.dingtalk.com/robot/send"
            f"?access_token={self.access_token}&{push_keys}"
        )

    def push(self, message: Message) -> None:
        message_body = message.message.content[0].body
        message_title = message.message.content[0].title

        body = {
            "at": {
                "isAtAll": False,
                "atUserIds": [],
            },
            "text": {
                "content": f"{message_title}\n{message_body}",
            },
            "msgtype": "text",
        }
        try:
            headers = {"Content-Type": "application/json"}
            response = requests.post(
                url=self._build_url(),
                data=json.dumps(body),
                headers=headers,
            )
            if response.status_code == 200:
                result = response.json()
                if result.get("errcode") == 0:
                    self.logger.info("消息发送成功!")
                else:
                    self.logger.error(
                        f"消息发送失败，错误码：{result['errcode']}, 说明：{result['errmsg']}"
                    )
            else:
                self.logger.error(
                    f"请求失败，状态码：{response.status_code}, 响应内容：{response.text}"
                )
        except Exception as e:
            self.logger.error(f"发送消息时发生错误：{e}")


SenderRegistry.register(DingTalkPlugin())
