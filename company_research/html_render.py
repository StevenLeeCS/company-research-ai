# Render validated company content as a standalone, static page.

from html import escape
from importlib.resources import files
import json
import re
from string import Template
from urllib.parse import urlsplit

from . import __version__
from .publication import homepage_url, publishable_profile
from .report_template import fixed_metric_display, metric_annotations, reader_metric_scope, country_examples, REGION_COUNTRY_LIMIT
from .source_policy import SOURCE_GROUPS, SOURCE_GROUP_LABELS, SOURCE_TYPE_LABELS

TEMPLATE_VERSION = 'company-report'


def _text(value):
    return escape(str(value), quote=True)


def _url(value):
    if not isinstance(value, str) or any(ord(c) < 33 for c in value):
        return ''
    try:
        parts = urlsplit(value)
        if parts.scheme not in ('http', 'https') or not parts.hostname:
            return ''
        if parts.username is not None or parts.password is not None:
            return ''
        parts.port
    except ValueError:
        return ''
    return value


def _link(url, label, class_name='text-link'):
    url = _url(url)
    if not url:
        return ''
    return f'<a class="{class_name}" href="{_text(url)}" target="_blank" rel="noopener noreferrer">{_text(label)}<span aria-hidden="true"> ↗</span></a>'


def _value(item):
    value = item['value']
    if value == '-':
        return '-', ''
    if isinstance(value, list):
        display = '；'.join((str(v['exchange']) + ' ' + str(v['ticker'])) if isinstance(v, dict) else str(v) for v in value)
    elif isinstance(value, bool):
        display = '是' if value else '否'
    else:
        display = str(value)
    fixed = fixed_metric_display(item, compact_currency=True)
    if fixed is not None:
        display = fixed
    elif item.get('display'):
        display = item['display']
    elif item.get('unit'):
        display += ' ' + item['unit']
    operator = item.get('operator')
    words = {'>': ('超过', '多于', '多家', '余', '>'), '>=': ('至少', '不少于', '>='),
             '<': ('少于', '不足', '<'), '<=': ('至多', '不超过', '<='), '~': ('约', '大约', '~')}
    if operator and operator != '=' and not any(word in display for word in words.get(operator, ())):
        display = operator + display
    scope = reader_metric_scope(item)
    context = [note for note in metric_annotations(item) if note != '非完整覆盖名单' or note not in scope]
    if scope and scope not in display + item['label']:
        context.append(scope)
    return display, ' · '.join(context)


def render_html(profile):
    if profile.get('artifact_kind') != 'company_profile':
        profile = publishable_profile(profile)
    sources = profile['sources']
    source_by_id = {source['id']: source for source in sources}
    numbers = {source['id']: i for i, source in enumerate(sources, 1)}

    def citations(ids):
        if not ids:
            return ''
        return '<sup class="citations">' + ' '.join(
            f'<a href="#source-{numbers[sid]}" aria-label="来源 {numbers[sid]}">[{numbers[sid]}]</a>' for sid in ids) + '</sup>'

    def paragraph(record, field='text'):
        if record[field] == '-':
            return '<p>-</p>'
        return '<p>' + _text(record[field]) + citations(record['source_ids']) + '</p>'

    def paragraphs(section):
        return ''.join(paragraph(record) for record in profile[section]['paragraphs'])

    sections = []

    def section(number, identifier, title, body):
        if not body:
            return
        sections.append((identifier, title,
            f'<section class="profile-section" id="{identifier}" aria-labelledby="heading-{identifier}">'
            f'<div class="section-heading"><h2 id="heading-{identifier}">{title}</h2><span class="chapter-number">{number:02d}</span></div>{body}</section>'))

    metrics = [[], []]
    metric_notes = []
    for item in profile['basic_info']:
        if item['value'] is None:
            continue
        display, context = _value(item)
        key = item['key']
        group = 1 if key in ('employees', 'revenue', 'current_year_revenue',
                            'international_revenue', 'international_revenue_share', 'sales_coverage') else 0
        scope = reader_metric_scope(item)
        times = []
        if item['value'] != '-':
            if item.get('as_of'):
                times.append('截至 ' + item['as_of'])
            if item.get('period'):
                period = item['period']
                year = period['start'][:4]
                full = period['start'] == year + '-01-01' and period['end'] == year + '-12-31'
                times.append(('财年 ' if period.get('basis') == 'fiscal_year' else '')
                             + (year + ' 年全年' if full else period['start'] + ' 至 ' + period['end']))
        if key == 'sales_coverage' and not times:
            times.append('资料截至 ' + profile['research_as_of'])
        note_parts = [part for part in metric_annotations(item) if part not in times] if group else []
        if scope and scope not in note_parts:
            note_parts.append(scope)
        if note_parts:
            metric_notes.append('<div id="note-' + _text(key) + '"><dt>' + _text(item['label'])
                                + '</dt><dd>' + _text(' · '.join(note_parts)) + citations(item['source_ids']) + '</dd></div>')
        if group:
            context = ' · '.join(times)
        elif scope:
            context = ' · '.join(metric_annotations(item))
        value_html = _text(display)
        if group == 1 and display != '-':
            match = re.fullmatch(r'([^\d]*?)([+-]?[\d,]+(?:\.\d+)?)([^\d]*)', display)
            if match:
                value_html = ('<span class="metric-value" aria-label="' + _text(display) + '"><strong>'
                              + _text(match[2]) + '</strong><span class="metric-unit">' + _text(match[3]) + '</span></span>')
                if match[1]:
                    value_html = value_html.replace('<strong>', '<span class="metric-affix">' + _text(match[1]) + '</span><strong>', 1)
        if group:
            original_display = fixed_metric_display(item)
            title = (' title="' + _text(original_display) + '"'
                     if original_display is not None and original_display != display else '')
            value_html = '<div class="metric-primary"' + title + '>' + value_html + '</div>'
        refs = citations(item['source_ids'])
        if group:
            if key == 'sales_coverage' and refs:
                refs = ('<details class="metric-references"><summary>' + str(len(item['source_ids']))
                        + '条来源</summary><div class="metric-reference-list">' + refs + '</div></details>')
            label = '<dt class="metric-heading"><span class="metric-label">' + _text(item['label']) + '</span>' + refs + '</dt>'
        else:
            label = '<dt>' + _text(item['label']) + '</dt>'
        metrics[group].append('<div class="metric" id="metric-' + _text(key) + '">' + label
            + '<dd>' + value_html + (refs if not group else '')
            + (('<small class="metric-period">' if group else '<small>') + _text(context) + '</small>' if context else '')
            + ('<a class="metric-note-link" href="#note-' + _text(key) + '">口径说明</a>' if scope and not group else '') + '</dd></div>')
    basic = ''.join('<dl class="' + name + '">' + ''.join(items) + '</dl>'
                    for name, items in zip(('identity-grid', 'finance-grid'), metrics) if items)
    if metric_notes:
        basic += '<details class="data-notes"><summary>数据口径与补充说明</summary><dl>' + ''.join(metric_notes) + '</dl></details>'
    section(1, 'overview', '企业概览', '<div class="prose">' + paragraphs('overview') + '</div>' if profile['overview']['paragraphs'] else '<p>-</p>')
    section(2, 'basic', '基本信息', basic)

    def industries(items):
        grouped = {}
        for item in items:
            children = grouped.setdefault(item['level1'].strip(), [])
            secondary = item['level2'].strip()
            if secondary not in children:
                children.append(secondary)
        return '<div class="industry-line" aria-label="行业分类">' + ''.join(
            '<span>' + _text(primary + ' / ' + '、'.join(children)) + '</span>'
            for primary, children in grouped.items()) + '</div>' if grouped else ''

    def service_cards(items):
        return ['<article class="business-card"><h5>' + (_link(item.get('website'), item['name']) or _text(item['name']))
            + (citations(item['source_ids']) if item['description'] == '-' else '')
            + '</h5>' + paragraph(item, 'description') + '</article>'
            for item in items]

    def card_group(cards, identifier):
        if not cards:
            return ''
        body = '<div class="card-grid">' + ''.join(cards[:6]) + '</div>'
        if len(cards) > 6:
            body += ('<details class="more-products" id="' + identifier + '"><summary>'
                     '<span class="when-closed">展开其余 ' + str(len(cards) - 6) + ' 项 ＋</span>'
                     '<span class="when-open">收起额外内容 −</span></summary><div class="card-grid">'
                     + ''.join(cards[6:]) + '</div><button type="button" data-collapse-products>收起额外内容 ↑</button></details>')
        return body

    business = ['<div class="prose">' + paragraphs('business') + '</div>'] if profile['business']['paragraphs'] else []
    brands = profile['business'].get('brands', [])
    if brands:
        business.append('<div class="business-toolbar"><nav class="brand-index" aria-label="品牌索引">'
            + ''.join('<a href="#brand-' + str(i) + '" aria-controls="brand-' + str(i) + '" aria-expanded="'
                      + ('true' if i == 1 else 'false') + '">' + _text(brand['name']) + '</a>' for i, brand in enumerate(brands, 1))
            + '</nav><div class="brand-controls"><button type="button" data-brands="open">展开全部</button>'
              '<span aria-hidden="true">/</span><button type="button" data-brands="close">收起全部</button></div></div>')
    for index, brand in enumerate(brands, 1):
        identifier = 'brand-' + str(index)
        preview = []
        counts = []
        for key, label, field in (('products', '产品', 'category'), ('services', '服务', 'name')):
            if brand[key]:
                counts.append(str(len(brand[key])) + ' 类' + label)
                preview.append('、'.join(item[field] for item in brand[key][:3]) + ('等' if len(brand[key]) > 3 else ''))
        body = '<details class="brand" id="' + identifier + '"' + (' open' if index == 1 else '') + '><summary class="brand-summary">'
        body += '<span class="brand-number">' + str(index).zfill(2) + '</span><span class="brand-summary-text"><h3>' + _text(brand['name'])
        body += (citations(brand['source_ids']) if brand['description'] == '-' else '') + '</h3><span class="brand-preview">' + _text('；'.join(preview)) + '</span></span>'
        body += '<span class="brand-counts">' + _text(' · '.join(counts)) + '</span><span class="brand-chevron" aria-hidden="true"></span></summary><div class="brand-body">'
        body += '<div class="brand-heading">' + _link(brand.get('website'), '品牌资料') + '</div>'
        body += industries(brand['industries']) + '<div class="prose">' + paragraph(brand, 'description') + '</div>'
        if brand['products']:
            cards = []
            for product in brand['products']:
                card = '<article class="business-card"><h5>' + (_link(product.get('website'), product['category']) or _text(product['category']))
                card += (citations(product['source_ids']) if product['description'] == '-' else '') + '</h5>' + paragraph(product, 'description')
                details = []
                for key, label in [('series', '主要系列'), ('representative_products', '代表产品')]:
                    if product[key]:
                        values = (_text('、'.join(product[key])) if key == 'series' else '、'.join(
                            _text(item['name']) for item in product[key]))
                        details.append('<div><dt>' + label + '</dt><dd>' + values + '</dd></div>')
                if details:
                    card += '<dl class="product-details">' + ''.join(details) + '</dl>'
                cards.append(card + '</article>')
            body += '<div class="product-group"><h4>主要产品</h4><span class="group-count">' + str(len(cards)) + ' 类</span>' + card_group(cards, identifier + '-products') + '</div>'
        if brand['services']:
            body += '<div class="product-group"><h4>主要服务</h4><span class="group-count">' + str(len(brand['services'])) + ' 类</span>' + card_group(service_cards(brand['services']), identifier + '-services') + '</div>'
        business.append(body + '</div></details>')
    if profile['business'].get('services'):
        business.append('<div class="company-services"><h3>公司服务</h3>' + card_group(service_cards(profile['business']['services']), 'company-services-more') + '</div>')
    section(3, 'business', '品牌、产品与服务', ''.join(business) or '<p>-</p>')

    global_body = '<div class="prose">' + paragraphs('global_presence') + '</div>' if profile['global_presence']['paragraphs'] else ''
    panels = []
    for group, title in [('market_regions', '全球市场覆盖'), ('operating_regions', '办公地、工厂与仓库')]:
        regions = [row for row in profile['global_presence'][group] if row['countries'] and row['countries'] != ['-']]
        if not regions:
            continue
        cards = []
        for row in regions:
            shown = country_examples(row, 'countries', REGION_COUNTRY_LIMIT)
            notes = (['展示部分国家/地区'] if len(shown) < len(row['countries']) else [])
            if row.get('coverage') == 'partial':
                notes.append('非完整覆盖名单')
            note = '（' + '，'.join(notes) + '）' if notes else ''
            cards.append('<article class="region"><h4>' + _text(row['region']) + '</h4><p>'
                         + _text('、'.join(shown)) + citations(row['source_ids']) + '</p>'
                         + ('<small>' + note + '</small>' if note else '') + '</article>')
        panels.append('<div class="presence-panel"><h3 class="subheading">' + title + '</h3><div class="region-grid">' + ''.join(cards) + '</div></div>')
    if panels:
        global_body += '<div class="presence-grid">' + ''.join(panels) + '</div>'
    section(4, 'global', '海外布局', global_body or '<p>-</p>')

    news = []
    for index, item in enumerate(sorted(profile['developments']['items'], key=lambda item: item['display_date'], reverse=True), 1):
        category = item.get('category')
        label = '<span class="news-category">' + _text(category) + '</span>' if category else ''
        state = {'planned': '计划', 'announced': '已公布'}.get(item['status'])
        badge = '<span class="status">' + state + '</span>' if state else ''
        importance = {'major': '重要动态', 'regular': '一般动态'}.get(item.get('importance'))
        if importance:
            badge += '<span class="status importance">' + importance + '</span>'
        body = paragraph(item, 'summary')
        future = item.get('future_plan')
        if future and future not in item['summary']:
            body += '<p>' + _text(future) + citations(item['source_ids']) + '</p>'
        original_links = []
        seen = set()
        for sid in item['source_ids']:
            source = source_by_id[sid]
            url = _url(source.get('url'))
            if source['type'] == 'supplementary' or not url or url in seen:
                continue
            seen.add(url)
            original_links.append(url)
        links = ''.join(_link(url, '查看原文' if len(original_links) == 1 else '原文 ' + str(i), 'event-source')
                        for i, url in enumerate(original_links, 1))
        news.append('<article class="news-item" id="event-' + str(index) + '">'
            + '<div class="news-date"><time datetime="' + _text(item['display_date']) + '">'
            + _text(item['display_date']) + '</time>' + label + '</div><div class="event-copy"><h3>'
            + _text(item['title']) + badge + '</h3><div class="news-excerpt">' + body + '</div>'
            + ('<div class="event-links">' + links + '</div>' if links else '') + '</div></article>')
    news_body = '<div class="news-list">' + ''.join(news) + '</div>' if news else '<p>-</p>'
    section(5, 'news', '海外动态', news_body)

    source_rows = {label: [] for label in SOURCE_GROUPS}
    for i, source in enumerate(sources, 1):
        details = [SOURCE_TYPE_LABELS[source['type']]]
        if source.get('published_at'):
            details.append('发布日期：' + source['published_at'])
        if source.get('report_period'):
            details.append(source['report_period'])
        if source.get('evidence_pages'):
            details.append('第 ' + '、'.join(str(page) for page in source['evidence_pages']) + ' 页')
        source_rows[SOURCE_GROUP_LABELS[source['type']]].append(f'<li id="source-{i}"><span class="source-number">[{i}]</span><div>'
            + ('<span class="source-label">补充资料</span>' if source['type'] == 'supplementary'
               else _link(source['url'], source['title'], 'source-link'))
            + ('<small>' + _text(' · '.join(details)) + '</small>' if details else '') + '</div></li>')
    grouped_sources = ''.join(
        '<section class="source-group"><h3>' + _text(label) + '</h3><ol class="source-list">'
        + ''.join(rows) + '</ol></section>' for label, rows in source_rows.items() if rows)
    source_body = '<section class="sources-section" id="sources" aria-labelledby="heading-sources"><div class="section-heading"><h2 id="heading-sources">资料来源</h2><span class="chapter-number">06</span></div>' + grouped_sources + '</section>'

    entity = profile['entity']
    identity = profile['input_context']
    def header_text(key):
        value = identity[key]
        return value if value.strip() else '-'

    name = next((identity[key] for key in ('name_zh', 'name_en') if identity[key].strip()), '-')
    legal = entity.get('legal_name_zh')
    logo = _url(identity['logo_url'])
    image = ('<img class="company-logo" src="' + _text(logo) + '" alt="' + _text(name + ' Logo')
             + '" referrerpolicy="no-referrer" onerror="this.hidden=true">') if logo else ''
    hero = '<div class="company-identity">' + image + '<div><div class="name-line"><h1>' + _text(name) + '</h1>'
    if identity['name_zh'].strip() and identity['name_en'].strip():
        hero += '<p class="english-name">' + _text(identity['name_en']) + '</p>'
    hero += '</div><dl class="company-classification">' + ''.join('<div><dt class="visually-hidden">' + label + '</dt><dd>'
        + _text(header_text(key)) + '</dd></div>' for key, label in (
            ('company_type', '大类'), ('industry_level1', '一级分类'), ('industry_level2', '二级分类'))
            if header_text(key) not in ('-', '—')) + '</dl></div></div>'
    website = next((url for value in (entity.get('corporate_website'), entity.get('corporate_website_en'),
                                    identity.get('official_website')) if (url := homepage_url(value))), None)
    hero += '<div class="company-actions">' + _link(website, '企业官网', 'official-button') + '</div>'
    overview = profile['overview']['paragraphs']
    description = overview[0]['text'][:180] if overview else name + '企业资料'
    structured = {'@context': 'https://schema.org', '@type': 'Organization', 'name': name}
    if legal:
        structured['legalName'] = legal
    if _url(website):
        structured['url'] = website
    if logo:
        structured['logo'] = logo
    structured_json = json.dumps(structured, ensure_ascii=False).replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    package = files('company_research').joinpath('assets')
    template = Template(package.joinpath('profile.html').read_text(encoding='utf-8'))
    navigation = []
    for identifier, title, _ in sections:
        navigation.append('<a href="#' + identifier + '">' + _text(title) + '</a>')
        if identifier == 'business' and brands:
            navigation.append('<div class="toc-brand-links" aria-label="品牌目录">' + ''.join(
                '<a href="#brand-' + str(i) + '">' + _text(brand['name']) + '</a>'
                for i, brand in enumerate(brands, 1)) + '</div>')
    navigation.append('<a href="#sources">资料来源</a>')
    return template.substitute(title=_text(name + '｜企业百科'), description=_text(description),
        css=package.joinpath('profile.css').read_text(encoding='utf-8'), hero=hero,
        script=package.joinpath('profile.js').read_text(encoding='utf-8'),
        navigation=''.join(navigation),
        sections=''.join(body for _, _, body in sections), sources=source_body,
        date=_text(profile['research_as_of']), structured_data=structured_json,
        template_version=_text(TEMPLATE_VERSION + '; company-research-toolkit/' + __version__))
