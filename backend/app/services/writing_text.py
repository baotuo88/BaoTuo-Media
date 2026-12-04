import json
import re

from app.services.provider_keys import AIError

SLOT = re.compile(r'\{\{([a-z][a-z0-9_.-]{0,79})\}\}')


def variables(system, template):
    text = system+'\n'+template
    rest = SLOT.sub('', text)
    names = sorted(set(SLOT.findall(text)))
    if '{{' in rest or '}}' in rest or len(names) > 22:
        raise AIError('invalid_template', '请使用 {{name}} 格式，最多 22 个变量。', 422)
    return names


def render(system, template, values):
    missing = set(variables(system, template)) - values.keys()
    if missing:
        raise AIError('missing_variable', '缺少模板变量：'+', '.join(sorted(missing)), 422)
    return SLOT.sub(lambda match: values[match[1]], system+'\n\n'+template)


def render_request(template, body):
    return render(template.system_prompt, template.user_template, {**body.values,
                  'brief':json.dumps(body.brief.model_dump(), ensure_ascii=False), 'source':body.source})
