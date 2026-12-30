"""A local, script-free view of Chai's OpenAPI operations."""

from html import escape

API_REFERENCE_STYLE = """
:root { color-scheme: light dark; font: 100%/1.55 system-ui, sans-serif; }
body { margin: 0; color: CanvasText; background: Canvas; }
main { max-width: 62rem; margin: auto; padding: 2rem clamp(1rem, 5vw, 3rem) 4rem; }
h1 { margin: 0; font-size: clamp(2rem, 5vw, 3.25rem); line-height: 1.15; }
nav { border-block: 1px solid GrayText; margin-block: 1.5rem 2rem; }
nav ul { display: flex; flex-wrap: wrap; gap: .25rem 1.25rem; padding: .5rem 0; list-style: none; }
nav a { display: inline-block; padding-block: .25rem; }
section { margin-block: 2rem; }
article { border-top: 1px solid GrayText; padding-block: .9rem; }
article h3, article p { margin: 0 0 .25rem; overflow-wrap: anywhere; }
article h3 { font-size: 1.125rem; }
article h3 span { border: 1px solid GrayText; padding: .1em .4em; font-size: .85em; }
article p { white-space: pre-line; }
article p:last-child { margin-bottom: 0; }
details summary { cursor: pointer; }
"""


def api_reference(schema):
    """Render each OpenAPI operation once, grouped by its first tag."""
    groups = {tag["name"]: [] for tag in schema["tags"]}
    for path, methods in sorted(schema["paths"].items()):
        for method, operation in sorted(methods.items()):
            tag = operation["tags"][0]
            description = operation.get("description", "")
            paragraphs = (
                "".join(f"<p>{escape(paragraph)}</p>" for paragraph in description.split("\n\n"))
                if description
                else ""
            )
            if len(description) > 250:
                paragraphs = f"<details><summary>Full description</summary>{paragraphs}</details>"
            groups.setdefault(tag, []).append(
                f"<article><h3><span>{escape(method.upper())}</span> "
                f"<code>{escape(path)}</code></h3><p>{escape(operation['summary'])}</p>"
                f"{paragraphs}</article>"
            )
    links = []
    sections = []
    for tag, rows in groups.items():
        if not rows:
            continue
        name = escape(tag.capitalize())
        anchor = escape(tag)
        links.append(f'<li><a href="#{anchor}">{name}</a></li>')
        sections.append(f'<section id="{anchor}"><h2>{name}</h2>{"".join(rows)}</section>')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chai API reference</title>
<link rel="icon" href="/assets/art/brand/app-icon-192.png">
<link rel="stylesheet" href="/api/docs.css">
</head>
<body><main>
<h1>Chai API reference</h1>
<p><a href="/api/openapi.json">OpenAPI document (JSON)</a></p>
<nav aria-label="API sections"><ul>{"".join(links)}</ul></nav>
{"".join(sections)}
</main></body>
</html>"""
