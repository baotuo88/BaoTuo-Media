"""Production never generates fixtures. Legacy adapters exist only for history tests."""
from app.services.provider_keys import AIError


def reject_simulation():
    # No environment flag or public endpoint can opt production back into mock output.
    raise AIError('simulation_disabled', '模拟生成已停用。文字创作请配置真实模型；生图和自动平台适配尚未开放。', 409)
