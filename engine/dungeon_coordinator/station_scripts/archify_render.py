"""Render a bounded Archify graph to an offline, interactive HTML document."""
from html import escape
import json
from pathlib import Path


SPEC_PATH = 'out/diagram-spec.json'
HTML_PATH = 'out/diagram.html'
AVAILABLE_THEMES = ('dark', 'light', 'auto')
DIAGRAM_TYPES = ('architecture', 'workflow', 'sequence', 'dataflow', 'lifecycle')
STYLES = """
:root{color-scheme:light dark;font:100%/1.5 system-ui,sans-serif}
html.dark{color-scheme:dark}html.light{color-scheme:light}
body{margin:0;padding:clamp(1rem,4vw,3rem);background:Canvas;color:CanvasText}
main{max-width:72rem;margin:auto}
h1{font-size:clamp(1.8rem,4vw,3rem);margin-block:0}
.eyebrow,small{color:GrayText}
nav{margin-block:1rem 1.75rem}
nav ul{display:flex;flex-wrap:wrap;gap:.5rem;list-style:none;padding:0}
nav a{display:block;padding:.35rem .65rem;border:1px solid GrayText;border-radius:.4rem}
.nodes{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));
  gap:1rem;align-items:start}
details{padding:.9rem;border:1px solid GrayText;border-radius:.65rem;overflow-wrap:anywhere}
details:target{outline:3px solid Highlight;outline-offset:3px}
summary{cursor:pointer;font-weight:700}
small{display:block;margin-top:.3rem}
ul.edges{margin:.5rem 0 0;padding-inline-start:1.5rem}
a{color:LinkText}
"""


def _short_text(value):
    return (isinstance(value, str) and 1 <= len(value) <= 160 and value.strip()
            and not any(ord(character) < 32 for character in value))


def _valid_node(node):
    return (isinstance(node, dict) and all(_short_text(node.get(key)) for key in ('id', 'label', 'group'))
            and isinstance(node.get('edges'), list) and len(node['edges']) <= 24
            and all(_short_text(edge) for edge in node['edges'])
            and len(set(node['edges'])) == len(node['edges']))


def _label(text):
    return escape(text).replace('!', '&#33;')


def render(raw):
    if len(raw) > 32_768:
        raise ValueError('Archify diagram spec exceeds its byte budget')
    spec = json.loads(raw.decode('utf-8'))
    nodes = spec.get('nodes') if isinstance(spec, dict) else None
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 32 or not all(_valid_node(node) for node in nodes):
        raise ValueError('Archify requires one to 32 valid diagram nodes')
    by_id = {node['id']: (index, _label(node['label'])) for index, node in enumerate(nodes, 1)}
    if len(by_id) != len(nodes) or any(edge not in by_id for node in nodes for edge in node['edges']):
        raise ValueError('Archify requires unique nodes and declared edge targets')
    theme = spec.get('theme', 'dark')
    diagram_type = spec.get('diagram_type', 'architecture')
    if theme not in AVAILABLE_THEMES or diagram_type not in DIAGRAM_TYPES:
        raise ValueError('Unknown Archify diagram type or theme')
    links = ''.join(f'<li><a href="#node-{index}">{label}</a></li>' for index, label in by_id.values())
    cards = []
    for index, node in enumerate(nodes, 1):
        label = by_id[node['id']][1]
        group = _label(node['group'])
        outgoing = ''.join(f'<li><a href="#node-{position}">{target}</a></li>'
                           for position, target in (by_id[edge] for edge in node['edges']))
        edges = f'<ul class="edges">{outgoing}</ul>' if outgoing else '<p>No outgoing connections.</p>'
        cards.append(f'<details id="node-{index}" open><summary>{label}</summary><small>{group}</small>{edges}</details>')
    doc = f"""<!doctype html>
<html lang="en" class="{theme}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="Explore diagram nodes and their outgoing connections.">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Archify diagram</title>
<style>{STYLES}</style>
</head>
<body><main>
<p class="eyebrow">{diagram_type.title()}</p>
<h1>Archify diagram</h1>
<nav aria-label="Diagram nodes"><ul>{links}</ul></nav>
<section aria-label="Nodes and connections" class="nodes">{"".join(cards)}</section>
</main></body>
</html>
""".encode()
    if len(doc) > 65_536:
        raise ValueError('Archify HTML exceeds its byte budget')
    return doc


def run(incoming, outgoing):
    with (incoming / SPEC_PATH).open('rb') as source:
        html = render(source.read(32_769))
    target = outgoing / HTML_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as stream:
        stream.write(html)


if __name__ == '__main__':
    run(Path('/room/in'), Path('/room/out'))
