from pushWork.registry import SenderRegistry
from app_logging import get_logger

logger = get_logger("MsgEdit")


def msg_print(msg):
    platforms = msg.platform
    for platform in platforms:
        sender = SenderRegistry.get(platform)
        if sender is None:
            logger.warning(f"平台 '{platform}' 不存在，请检查发送插件是否正确加载")
            continue
        if not sender.is_enabled():
            logger.warning(f"平台 '{platform}' 未启用，请在配置文件中开启")
            continue
        sender.push(msg)
        logger.info(f"收到一条 {platform} 推送")
