"""Writing workspace metadata and versioned starter prompts."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = '0004_writing'
down_revision = '0003_ai_models'
branch_labels = depends_on = None

SEEDS = {
    'ideas': ('选题生成', '根据目标平台、受众、关键词及内容方向提出指定数量的不同选题。'),
    'titles': ('标题生成', '根据主题或原文提出指定数量的标题；可改写原标题。按指定风格提供评分及理由，仅是编辑建议，不是点击率预测。'),
    'plan': ('内容策划', '分析目标受众，建议切入角度、文章结构、分段要点和创作目标。'),
    'outline': ('大纲生成', '生成层次清晰的大纲，每节列出目的和素材缺口。'),
    'long': ('长文写作', '结合素材与大纲，按目标长度写有分节的完整文章。'),
    'short': ('短文写作', '根据主题和目标长度创作紧凑的短文。'),
    'rewrite': ('内容改写', '改写给定文本，保留原意，遵循指定语气。'),
    'polish': ('内容润色', '改善措辞和衔接，不改变事实表述。'),
    'expand': ('内容扩写', '扩展给定段落，不虚构数据或来源。'),
    'summary': ('摘要生成', '概括正文核心观点，输出独立摘要。'),
    'seo': ('SEO 优化', '提出自然的关键词、标题与结构建议，不保证排名。'),
    'check': ('内容检查', '区分措辞问题与待核实事实，指出依据缺口。'),
    'continue': ('续写', '承接给定结尾，仅写后续内容。'),
    'section': ('分段生成', '只写用户选定的大纲章节。'),
    'shorten': ('内容缩写', '压缩篇幅，保留关键论点。'),
    'correct': ('纠错', '纠正错字、语法和标点，不自行断言未经验证的事实。'),
    'tone': ('调整语气', '按目标受众和指定语气重述原文。'),
    'lead': ('导语', '根据正文拟一段导语，不虚构事实。'),
}


def upgrade():
    for table, name, typ, default in (
        ('ideas','kind',sa.String(10),"'idea'"), ('ideas','favorite',sa.Boolean(),'false'),
        ('documents','tags',JSONB(),"'[]'::jsonb"), ('document_versions','details',JSONB(),"'{}'::jsonb"),
        ('prompt_templates','category',sa.String(40),"'custom'")):
        op.add_column(table, sa.Column(name, typ, nullable=False, server_default=sa.text(default)))
    for key, (name, instruction) in SEEDS.items():
        op.execute(sa.text("INSERT INTO prompt_templates(template_key,version,name,category,system_prompt,user_template,variables) "
                           "VALUES (:key,1,:name,:category,:instruction,:template,'[\"brief\",\"source\"]'::jsonb) "
                           "ON CONFLICT (template_key,version) DO NOTHING").bindparams(key='writing.'+key, name=name,
                           category=key, instruction=instruction, template='创作要求：{{brief}}\n素材或选区：{{source}}'))


def downgrade():
    for key, (_, instruction) in SEEDS.items():
        op.execute(sa.text('DELETE FROM prompt_templates WHERE template_key=:key AND category=:cat AND version=1 AND system_prompt=:instruction')
                   .bindparams(key='writing.'+key, cat=key, instruction=instruction))
    for table, field in [('ideas','kind'),('ideas','favorite'),('documents','tags'),('document_versions','details'),('prompt_templates','category')]:
        op.drop_column(table, field)
