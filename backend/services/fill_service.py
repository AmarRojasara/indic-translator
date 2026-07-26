"""
Template fill service — replaces placeholders with translated values in HTML.
"""
from __future__ import annotations
from bs4 import BeautifulSoup, NavigableString


def fill_template(html: str, translations: dict[str, str], blank_marker: str = "") -> str:
    """Fill template HTML with translated values."""
    soup = BeautifulSoup(html, 'html.parser')

    for field_id, value in translations.items():
        nodes = soup.find_all(attrs={"data-field": field_id})
        for node in nodes:
            if value:
                node.string = value
            elif blank_marker:
                node.string = blank_marker

    return str(soup)


def fill_template_from_blocks(html: str, translated_map: dict[str, str]) -> str:
    """Fill template using original text -> translated text mapping."""
    soup = BeautifulSoup(html, 'html.parser')

    def walk_and_replace(container):
        for child in container.children:
            if hasattr(child, 'children'):
                walk_and_replace(child)
            elif child.string:
                original = child.string.strip()
                if original in translated_map:
                    child.string = child.string.replace(original, translated_map[original])

    walk_and_replace(soup)
    return str(soup)


def remove_texts_from_html(html: str, texts_to_remove: list[str]) -> str:
    """Remove specified texts from template HTML (for print module).

    Handles text that spans multiple NavigableString nodes by working
    at the block-element level: if a block's full text contains a removal
    target, the target substring is stripped from the block's text nodes.
    """
    if not texts_to_remove:
        return html

    soup = BeautifulSoup(html, 'html.parser')
    BLOCK_TAGS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'td', 'th', 'li', 'div', 'span'}

    def _get_text_nodes(element):
        """Collect all leaf NavigableString descendants."""
        nodes = []
        for child in element.children:
            if isinstance(child, NavigableString):
                nodes.append(child)
            elif hasattr(child, 'children'):
                nodes.extend(_get_text_nodes(child))
        return nodes

    for element in soup.find_all(True):
        if element.name not in BLOCK_TAGS:
            continue
        if element.find_parent(BLOCK_TAGS):
            continue

        full_text = element.get_text()
        if not full_text.strip():
            continue

        matched = None
        for remove_text in texts_to_remove:
            if remove_text and remove_text in full_text:
                matched = remove_text
                break

        if not matched:
            continue

        text_nodes = _get_text_nodes(element)
        remaining = matched
        for node in text_nodes:
            if not remaining:
                break
            node_text = str(node)
            if not node_text:
                continue
            if remaining in node_text:
                node.replace_with(NavigableString(node_text.replace(remaining, '', 1)))
                remaining = ''
                break
            elif node_text in remaining:
                remaining = remaining.replace(node_text, '', 1)
                node.replace_with(NavigableString(''))
            else:
                idx = remaining.find(node_text)
                if idx == 0:
                    remaining = remaining[len(node_text):]
                    node.replace_with(NavigableString(''))
                else:
                    overlap = False
                    for end in range(len(node_text), 0, -1):
                        prefix = node_text[:end]
                        if remaining.startswith(prefix):
                            remaining = remaining[end:]
                            node.replace_with(NavigableString(node_text[end:]))
                            overlap = True
                            break
                    if not overlap:
                        continue

    return str(soup)
