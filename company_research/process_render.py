"""Render the evidence appendix from the same structured data as the public JSON."""

from . import __version__
from .source_policy import SOURCE_GROUPS, SOURCE_GROUP_LABELS, SOURCE_TYPE_LABELS


def render_process(profile, text, link, citations):
    process = profile['research_process']
    sources = {source['id']: (i, source) for i, source in enumerate(profile['sources'], 1)}

    def table(headers, rows):
        if not rows:
            return '<p>-</p>'
        return ('<div class="process-table-wrap"><table><thead><tr>'
                + ''.join('<th scope="col">' + text(h) + '</th>' for h in headers)
                + '</tr></thead><tbody>'
                + ''.join('<tr>' + ''.join('<td>' + cell + '</td>' for cell in row) + '</tr>' for row in rows)
                + '</tbody></table></div>')

    def group(title, body):
        return '<section class="process-group"><h2>' + text(title) + '</h2>' + body + '</section>'

    context = profile['input_context']
    window = profile['window']
    info = [
        ('Research subject', profile['entity']['name_zh'] + ' · ' + profile['entity']['scope']),
        ('Starting website', context['official_website']),
        ('Research cutoff', profile['research_as_of']),
        ('Development window', window['start'] + ' — ' + window['end']),
        ('Prepared on', profile['generated_on']),
        ('Supplementary material', 'Used' if any(s['type'] == 'supplementary' for s in profile['sources']) else 'Not used'),
    ]
    body = group('Research information', '<dl class="process-info">' + ''.join(
        '<div><dt>' + text(k) + '</dt><dd>' + text(v) + '</dd></div>' for k, v in info) + '</dl>')
    body += group('Evidence summary', table(('Topic', 'Evidence and scope', 'Sources'), [
        (text(row['topic']), text(row['text']), citations(row['source_ids'])) for row in process['summary']]))

    cards = {label: [] for label in SOURCE_GROUPS}
    for note in process['source_notes']:
        number, source = sources[note['source_id']]
        metadata = ('Source ID: ' + text(source['id']) + ' · Group: ' + text(SOURCE_GROUP_LABELS[source['type']])
            + ' · Type: ' + text(SOURCE_TYPE_LABELS[source['type']])
            + ' · Published: ' + text(source.get('published_at') or '-')
            + ' · Accessed: ' + text(source['accessed_on']))
        content = '<p class="process-source-meta">' + metadata + '</p>'
        if source['type'] != 'supplementary':
            content += link(source['url'], 'Original source')
        if source.get('evidence_pages'):
            content += '<p>Report pages: ' + text(', '.join(str(n) for n in source['evidence_pages'])) + '</p>'
        content += '<h4>Locator</h4><p>' + text(note['locator']) + '</p>'
        content += '<h4>Short original excerpts</h4>'
        if note['excerpts']:
            content += ''.join('<blockquote>' + text(quote) + '</blockquote>' for quote in note['excerpts'])
        else:
            content += '<p>' + text(note.get('excerpt_note') or 'Supplied originals are not public.') + '</p>'
        content += '<h4>English synthesis</h4><p>' + text(note['summary']) + '</p>'
        content += '<h4>Use limits</h4><p>' + text(note['limitations']) + '</p>'
        cards[SOURCE_GROUP_LABELS[source['type']]].append('<details class="process-source" id="process-source-' + str(number) + '"><summary>'
                     + text('[' + str(number) + '] ' + source['title']) + '</summary><div class="process-source-body">'
                     + content + '</div></details>')
    body += group('Source notes', ''.join(
        '<section class="process-source-group"><h3>' + text(label) + '</h3>'
        + ''.join(rows) + '</section>' for label, rows in cards.items() if rows))
    body += group('Cross-checks and decisions', table(('Topic', 'Difference or issue', 'Decision and handling'), [
        (text(row['topic']), text(row['description']), text(row['resolution']) + citations(row['source_ids']))
        for row in process['cross_checks']]))
    labels = {'basic_info': 'Key information and operations', 'business': 'Brands, products and services',
              'global_presence': 'Geographic presence', 'developments': 'Recent developments'}
    coverage = table(('Research area', 'Sources checked', 'Findings and scope'), [
        (text(labels[row['area']]), text(row['checked']), text(row['findings']) + citations(row['source_ids']))
        for row in process['coverage']])
    coverage += '<h3>Remaining gaps and limitations</h3>' + table(('Topic', 'Specific gap or limitation'), [
        (text(row['topic']), text(row['description']) + citations(row['source_ids'])) for row in process['limitations']])
    coverage += '<h3>Unavailable sources</h3>' + table(('URL and attempt date', 'Failure', 'Alternative or handling'), [
        (link(row['url'], row['url']) + '<small>' + text(row['attempted_on']) + '</small>',
         text(row['reason']), text(row['handling'])) for row in process['failed_sources']])
    body += group('Coverage and remaining gaps', coverage)
    return '<section class="process-body" id="research-process">' + body + '</section>'


def render_process_html(document):
    from importlib.resources import files
    from .html_render import _text, _link
    numbers = {source['id']: i for i, source in enumerate(document['sources'], 1)}
    def citations(ids):
        return '<sup class="citations">' + ' '.join(
            f'<a href="#process-source-{numbers[sid]}">[{numbers[sid]}]</a>' for sid in ids) + '</sup>' if ids else ''
    name = document['input_context']['name_zh'] or document['input_context']['name_en']
    css = files('company_research').joinpath('assets', 'profile.css').read_text('utf-8')
    body = render_process(document, _text, _link, citations)
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="generator" content="company-research-toolkit/' + _text(__version__) + '">'
            '<title>' + _text(name + ' | Research record') + '</title><style>' + css + '</style></head>'
            '<body><main class="container"><div class="company-hero"><h1>' + _text(name)
            + ' · Research record</h1></div>' + body + '</main><script>'
            'function reveal(){const id=decodeURIComponent(location.hash.slice(1));'
            'const el=document.getElementById(id);if(el){if(el.tagName==="DETAILS")el.open=true;el.scrollIntoView();}}'
            'window.addEventListener("hashchange",reveal);document.addEventListener("click",e=>{'
            'const link=e.target.closest("a");'
            'if(link&&(link.getAttribute("href")||"").startsWith("#"))setTimeout(reveal,0);});if(location.hash)reveal();'
            '</script></body></html>')
