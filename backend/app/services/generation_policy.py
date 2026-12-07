"""Production never generates fixtures. Legacy adapters exist only for history tests."""
from app.services.provider_keys import AIError


def reject_simulation():
    # No environment flag or public endpoint can opt production back into mock output.
    raise AIError('simulation_disabled', '模拟生成已停用。请配置真实模型，通过真实写作、生图或平台改写入口创建新任务。', 409)
