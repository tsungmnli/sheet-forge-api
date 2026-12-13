"""header.xml 패치: charPr 0 글꼴·크기, fontfaces 추가, paraPr 추가, 개수 갱신 (설계 2장 header_patch)."""
import re
from xml.sax.saxutils import quoteattr

from .errors import TemplateError
from .layout import LayoutContext
from .registry import StyleRegistry

from .text_style import BOLD, ITALIC, STRIKE, UNDERLINE

# 글자 종류별 글꼴 칸 전부(hh:fontRef 속성 순서). 일부만 바꾸면 기호·한자 등이 템플릿 글꼴로 남는다.
# HANGUL·LATIN은 [검증 t17b], 나머지는 [제안: 한글 확인 필요]
_FONT_LANGS = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")


def _fontface_span(xml: str, lang: str):
    m = re.search(rf'<hh:fontface lang="{lang}" fontCnt="(\d+)">(.*?)</hh:fontface>', xml, re.S)
    if not m:
        raise TemplateError(f"fontface {lang}을 찾지 못함")
    return m


def _ensure_font(xml: str, lang: str, face: str):
    """(새 xml, 글꼴 id). 같은 이름이 있으면 재사용하고, 없으면 새 id로 추가(fontCnt 갱신)."""
    m = _fontface_span(xml, lang)
    body = m.group(2)
    for fm in re.finditer(r'<hh:font id="(\d+)" face="([^"]*)"', body):
        if fm.group(2) == face:
            return xml, int(fm.group(1))
    ids = [int(x) for x in re.findall(r'<hh:font id="(\d+)"', body)]
    new_id = max(ids) + 1 if ids else 0
    font = (f'<hh:font id="{new_id}" face={quoteattr(face)} type="TTF" isEmbedded="0">'
            '<hh:typeInfo familyType="FCAT_GOTHIC" weight="6" proportion="4" contrast="0" '
            'strokeVariation="1" armStyle="1" letterform="1" midline="1" xHeight="1"/></hh:font>')
    new = f'<hh:fontface lang="{lang}" fontCnt="{len(ids) + 1}">{body}{font}</hh:fontface>'
    return xml[:m.start()] + new + xml[m.end():], new_id


def _styled_char(base_xml: str, cid: int, mask: int) -> str:
    """글자 모양을 복사해 서식을 더한다. 모양은 한글에서 만든 sample.hwpx의 charPr 7~10을 따른다."""
    x, n = re.subn(r'<hh:charPr id="\d+"', f'<hh:charPr id="{cid}"', base_xml, count=1)
    marks = ("<hh:italic/>" if mask & ITALIC else "") + ("<hh:bold/>" if mask & BOLD else "")
    x, u = re.subn(r'(?=<hh:underline )', marks, x, count=1)
    if mask & UNDERLINE:
        x, u = re.subn(r'(<hh:underline type=")\w+(")', r'\g<1>BOTTOM\2', x, count=1)
    k = 1
    if mask & STRIKE:
        x, k = re.subn(r'(<hh:strikeout shape=")\w+(")', r'\g<1>SOLID\2', x, count=1)
    if not (n and u and k):
        raise TemplateError("charPr에서 서식 자리를 찾지 못함")
    return x


def patch_header(header_xml: str, layout: LayoutContext, font_name: str, registry: StyleRegistry) -> str:
    xml = header_xml
    # 1) 글꼴
    font_ids = {}
    for lang in _FONT_LANGS:
        xml, font_ids[lang] = _ensure_font(xml, lang, font_name)
    # 2) charPr 0: 크기 + fontRef [검증 t17a, t17b]
    m = re.search(r'<hh:charPr id="0" .*?</hh:charPr>', xml, re.S)
    if not m:
        raise TemplateError("charPr id=0을 찾지 못함")
    c = m.group(0)
    c = re.sub(r'(<hh:charPr id="0" height=")\d+(")', rf'\g<1>{layout.font_hwp}\2', c, count=1)
    refs = " ".join(f'{lang.lower()}="{font_ids[lang]}"' for lang in _FONT_LANGS)
    c, n = re.subn(r'<hh:fontRef [^>]*/>', f'<hh:fontRef {refs}/>', c, count=1)
    if n != 1:
        raise TemplateError("charPr 0의 fontRef를 찾지 못함")
    xml = xml[:m.start()] + c + xml[m.end():]
    # 2-1) 크기만 다른 글자 모양 추가(제목 표): 고친 charPr 0을 복사해 id·크기만 바꾼다 + itemCnt 갱신
    chars = registry.new_chars
    styled = registry.new_styled_chars
    if chars or styled:
        cm = re.search(r'<hh:charProperties itemCnt="(\d+)">', xml)
        if not cm or "</hh:charProperties>" not in xml:
            raise TemplateError("charProperties를 찾지 못함")
        parts = []   # (id, xml). 크기·글꼴 글자 모양과 서식 글자 모양의 id가 섞이므로 마지막에 id 순으로 넣는다
        by_id = {0: c}
        for cid, h, face in sorted(chars, key=lambda x: x[0]):
            cc = re.sub(r'<hh:charPr id="0" height="\d+"', f'<hh:charPr id="{cid}" height="{h}"', c, count=1)
            if face:   # 본문과 다른 글꼴: 7개 언어 칸 모두에 넣고 글꼴 참조를 바꾼다
                ids = {}
                for lang in _FONT_LANGS:
                    xml, ids[lang] = _ensure_font(xml, lang, face)
                refs2 = " ".join(f'{lang.lower()}="{ids[lang]}"' for lang in _FONT_LANGS)
                cc = re.sub(r'<hh:fontRef [^>]*/>', f'<hh:fontRef {refs2}/>', cc, count=1)
            parts.append((cid, cc))
            by_id[cid] = cc
        for cid, base, mask in styled:
            parts.append((cid, _styled_char(by_id[base], cid, mask)))
        added = "".join(x for _, x in sorted(parts))
        cm = re.search(r'<hh:charProperties itemCnt="(\d+)">', xml)   # 글꼴을 넣으면 xml이 바뀌므로 다시 찾는다
        xml = xml.replace(cm.group(0), f'<hh:charProperties itemCnt="{int(cm.group(1)) + len(parts)}">', 1)
        xml = xml.replace("</hh:charProperties>", added + "</hh:charProperties>", 1)
    # 3) paraPr 추가 + itemCnt 갱신 [검증 4.5]
    new = registry.new_para_xml
    if new:
        pm = re.search(r'<hh:paraProperties itemCnt="(\d+)">', xml)
        if not pm or "</hh:paraProperties>" not in xml:
            raise TemplateError("paraProperties를 찾지 못함")
        cnt = int(pm.group(1)) + len(new)
        xml = xml.replace(pm.group(0), f'<hh:paraProperties itemCnt="{cnt}">', 1)
        xml = xml.replace("</hh:paraProperties>", "".join(new) + "</hh:paraProperties>", 1)
    # 3-1) 목록 번호 정의 추가 + itemCnt 갱신 (목록마다 처음부터 다시 세는 새 정의)
    nums = registry.new_numbering_xml
    if nums:
        nm = re.search(r'<hh:numberings itemCnt="(\d+)">', xml)
        if not nm or "</hh:numberings>" not in xml:
            raise TemplateError("numberings를 찾지 못함")
        xml = xml.replace(nm.group(0), f'<hh:numberings itemCnt="{int(nm.group(1)) + len(nums)}">', 1)
        xml = xml.replace("</hh:numberings>", "".join(nums) + "</hh:numberings>", 1)
    # 3-2) 글머리표 정의 추가: 번호 정의 바로 뒤(hh:refList 순서: numberings → bullets → paraProperties)
    bullets = registry.new_bullet_xml
    if bullets:
        bm = re.search(r'<hh:bullets itemCnt="(\d+)">', xml)
        if bm:
            xml = xml.replace(bm.group(0), f'<hh:bullets itemCnt="{int(bm.group(1)) + len(bullets)}">', 1)
            xml = xml.replace("</hh:bullets>", "".join(bullets) + "</hh:bullets>", 1)
        else:
            if "</hh:numberings>" not in xml:
                raise TemplateError("numberings를 찾지 못함(글머리표를 그 뒤에 넣는다)")
            block = f'<hh:bullets itemCnt="{len(bullets)}">' + "".join(bullets) + "</hh:bullets>"
            xml = xml.replace("</hh:numberings>", "</hh:numberings>" + block, 1)
    # 4) tabPr 추가 + itemCnt 갱신 [검증 4.7.1]
    tabs = registry.new_tab_xml
    if tabs:
        tm = re.search(r'<hh:tabProperties itemCnt="(\d+)">', xml)
        if not tm or "</hh:tabProperties>" not in xml:
            raise TemplateError("tabProperties를 찾지 못함")
        xml = xml.replace(tm.group(0), f'<hh:tabProperties itemCnt="{int(tm.group(1)) + len(tabs)}">', 1)
        xml = xml.replace("</hh:tabProperties>", "".join(tabs) + "</hh:tabProperties>", 1)
    # 5) borderFill 추가 + itemCnt 갱신 (표 테두리)
    borders = registry.new_border_xml
    if borders:
        bm = re.search(r'<hh:borderFills itemCnt="(\d+)">', xml)
        if not bm or "</hh:borderFills>" not in xml:
            raise TemplateError("borderFills를 찾지 못함")
        xml = xml.replace(bm.group(0), f'<hh:borderFills itemCnt="{int(bm.group(1)) + len(borders)}">', 1)
        xml = xml.replace("</hh:borderFills>", "".join(borders) + "</hh:borderFills>", 1)
    return xml
