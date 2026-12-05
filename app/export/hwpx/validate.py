"""사후 검증 (설계 12장). 실패하면 내부 버그로 보고 파일을 반환하지 않는다."""
import io
import re
import zipfile

from lxml import etree

from .errors import InternalValidationError

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH = "http://www.hancom.co.kr/hwpml/2011/head"
HC = "http://www.hancom.co.kr/hwpml/2011/core"
OPF = "http://www.idpf.org/2007/opf/"


def validate_package(data: bytes) -> list:
    problems: list = []
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return ["zip을 열 수 없음"]
    infos = z.infolist()
    if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED:
        problems.append("zip 첫 항목이 무압축 mimetype이 아님")
    xml_docs = {}
    for i in infos:
        if i.filename.endswith((".xml", ".hpf", ".rdf")):
            try:
                xml_docs[i.filename] = etree.fromstring(z.read(i.filename))
            except etree.XMLSyntaxError as ex:
                problems.append(f"{i.filename}: well-formed 아님 ({ex})")
    if problems or "Contents/header.xml" not in xml_docs or "Contents/section0.xml" not in xml_docs:
        return problems or ["header/section0 없음"]
    head, sec = xml_docs["Contents/header.xml"], xml_docs["Contents/section0.xml"]

    def ids_of(tag):
        return [e.get("id") for e in head.iter(f"{{{HH}}}{tag}")]

    para_ids, char_ids = set(ids_of("paraPr")), set(ids_of("charPr"))
    tab_ids = set(ids_of("tabPr"))
    for container, child, label in (("paraProperties", "paraPr", "paraProperties"),
                                    ("charProperties", "charPr", "charProperties"),
                                    ("tabProperties", "tabPr", "tabProperties")):
        for c in head.iter(f"{{{HH}}}{container}"):
            real = len(c.findall(f"{{{HH}}}{child}"))
            if int(c.get("itemCnt")) != real:
                problems.append(f"{label} itemCnt={c.get('itemCnt')} 실제={real}")
    if len(ids_of("paraPr")) != len(para_ids):
        problems.append("paraPr id 중복")
    for ff in head.iter(f"{{{HH}}}fontface"):
        real = len(ff.findall(f"{{{HH}}}font"))
        if int(ff.get("fontCnt")) != real:
            problems.append(f"fontface {ff.get('lang')} fontCnt={ff.get('fontCnt')} 실제={real}")
        fids = [f.get("id") for f in ff.findall(f"{{{HH}}}font")]
        if len(set(fids)) != len(fids):
            problems.append(f"fontface {ff.get('lang')} font id 중복")
    # charPr 0이 가리키는 글꼴 존재
    faces = {ff.get("lang"): {f.get("id") for f in ff.findall(f"{{{HH}}}font")} for ff in head.iter(f"{{{HH}}}fontface")}
    for cp in head.iter(f"{{{HH}}}charPr"):
        ref = cp.find(f"{{{HH}}}fontRef")
        for lang, attr in (("HANGUL", "hangul"), ("LATIN", "latin")):
            if ref is not None and ref.get(attr) not in faces.get(lang, set()):
                problems.append(f"charPr {cp.get('id')}의 fontRef {attr}={ref.get(attr)} 글꼴 없음")
    seen = set()
    for p in sec.iter(f"{{{HP}}}p"):
        if p.get("id") in seen:
            problems.append(f"문단 id 중복 {p.get('id')}")
        seen.add(p.get("id"))
        if p.get("paraPrIDRef") not in para_ids:
            problems.append(f"paraPrIDRef={p.get('paraPrIDRef')} 없음")
        tref = None
    for r in sec.iter(f"{{{HP}}}run"):
        if r.get("charPrIDRef") not in char_ids:
            problems.append(f"charPrIDRef={r.get('charPrIDRef')} 없음")
    # 수식: id·zOrder 고유, 스크립트 존재, sz·baseLine 0 [검증 t6a/t6b], baseUnit 양수
    eq_ids, eq_z = set(), set()
    for e in sec.iter(f"{{{HP}}}equation"):
        if e.get("id") in eq_ids or e.get("id") in seen:
            problems.append(f"수식 id 중복 {e.get('id')}")
        eq_ids.add(e.get("id"))
        if e.get("zOrder") in eq_z:
            problems.append(f"수식 zOrder 중복 {e.get('zOrder')}")
        eq_z.add(e.get("zOrder"))
        script = e.find(f"{{{HP}}}script")
        if script is None or not (script.text or "").strip():
            problems.append(f"수식 {e.get('id')}: 스크립트가 비어 있음")
        sz = e.find(f"{{{HP}}}sz")
        if e.get("baseLine") != "0" or sz is None or sz.get("width") != "0" or sz.get("height") != "0":
            problems.append(f"수식 {e.get('id')}: sz·baseLine이 0이 아님(겹침 위험, t6b)")
        if not (e.get("baseUnit") or "").isdigit() or int(e.get("baseUnit")) <= 0:
            problems.append(f"수식 {e.get('id')}: baseUnit이 올바르지 않음")
    # 그림: id·zOrder 고유, binaryItemIDRef가 manifest에 있음, sz > 0
    hpf = xml_docs.get("Contents/content.hpf")
    manifest_ids = {it.get("id") for it in hpf.iter(f"{{{OPF}}}item")} if hpf is not None else set()
    pic_ids, pic_z = set(), set()
    for e in sec.iter(f"{{{HP}}}pic"):
        if e.get("id") in pic_ids or e.get("id") in eq_ids or e.get("id") in seen:
            problems.append(f"그림 id 중복 {e.get('id')}")
        pic_ids.add(e.get("id"))
        if e.get("zOrder") in pic_z or e.get("zOrder") in eq_z:
            problems.append(f"그림 zOrder 중복 {e.get('zOrder')}")
        pic_z.add(e.get("zOrder"))
        img = e.find(f"{{{HC}}}img")
        if img is None or img.get("binaryItemIDRef") not in manifest_ids:
            problems.append(f"그림 {e.get('id')}: binaryItemIDRef가 manifest에 없음")
        sz = e.find(f"{{{HP}}}sz")
        if sz is None or int(sz.get("width", 0)) <= 0 or int(sz.get("height", 0)) <= 0:
            problems.append(f"그림 {e.get('id')}: sz가 올바르지 않음")
    # 묶음 개체(<보기> 상자): id 고유, 크기 > 0, 글상자 안 문단 모양이 존재(문단 검사는 위에서 중첩 문단까지 이미 함)
    box_ids = set()
    for e in sec.iter(f"{{{HP}}}container"):
        if e.get("id") in box_ids or e.get("id") in eq_ids or e.get("id") in pic_ids or e.get("id") in seen:
            problems.append(f"묶음 개체 id 중복 {e.get('id')}")
        box_ids.add(e.get("id"))
        sz = e.find(f"{{{HP}}}sz")
        if sz is None or int(sz.get("width", 0)) <= 0 or int(sz.get("height", 0)) <= 0:
            problems.append(f"묶음 개체 {e.get('id')}: sz가 올바르지 않음")
    # 제목 없는 상자: 묶음 개체 안의 글상자(groupLevel=1)가 아닌 단독 글상자(groupLevel=0)
    for e in sec.iter(f"{{{HP}}}rect"):
        if e.get("groupLevel") != "0":
            continue
        if e.get("id") in box_ids or e.get("id") in eq_ids or e.get("id") in pic_ids or e.get("id") in seen:
            problems.append(f"글상자 id 중복 {e.get('id')}")
        box_ids.add(e.get("id"))
        sz = e.find(f"{{{HP}}}sz")
        if sz is None or int(sz.get("width", 0)) <= 0 or int(sz.get("height", 0)) <= 0:
            problems.append(f"글상자 {e.get('id')}: sz가 올바르지 않음")
    # 표: id 고유, 행·열 수 일치, 행마다 칸 폭 합 = 표 폭, 칸 모양(borderFill) 존재, borderFills itemCnt
    border_ids = set(ids_of("borderFill"))
    for bf in head.iter(f"{{{HH}}}borderFills"):
        real = len(bf.findall(f"{{{HH}}}borderFill"))
        if int(bf.get("itemCnt")) != real:
            problems.append(f"borderFills itemCnt={bf.get('itemCnt')} 실제={real}")
    tbl_ids = set()
    for e in sec.iter(f"{{{HP}}}tbl"):
        tid = e.get("id")
        if tid in tbl_ids or tid in box_ids or tid in eq_ids or tid in pic_ids or tid in seen:
            problems.append(f"표 id 중복 {tid}")
        tbl_ids.add(tid)
        trs = e.findall(f"{{{HP}}}tr")
        width = int(e.find(f"{{{HP}}}sz").get("width", 0))
        if int(e.get("rowCnt")) != len(trs):
            problems.append(f"표 {tid}: rowCnt={e.get('rowCnt')} 실제={len(trs)}")
        if e.get("borderFillIDRef") not in border_ids:
            problems.append(f"표 {tid}: borderFillIDRef={e.get('borderFillIDRef')} 없음")
        # 합친 칸(cellSpan)이 있으면 덮인 칸의 hp:tc가 없으므로, 칸이 차지하는 (행, 열) 자리로 센다
        colcnt = int(e.get("colCnt"))
        grid = {}
        for ri, tr in enumerate(trs):
            nxt = 0
            for tc in tr.findall(f"{{{HP}}}tc"):
                addr, span = tc.find(f"{{{HP}}}cellAddr"), tc.find(f"{{{HP}}}cellSpan")
                r0 = int(addr.get("rowAddr")) if addr is not None else ri
                c0 = int(addr.get("colAddr")) if addr is not None else nxt
                rs = int(span.get("rowSpan", 1)) if span is not None else 1
                cs = int(span.get("colSpan", 1)) if span is not None else 1
                nxt = c0 + cs
                if r0 + rs > len(trs) or c0 + cs > colcnt:
                    problems.append(f"표 {tid} {ri}행: 합친 칸이 표 밖으로 나감")
                for i in range(r0, r0 + rs):
                    for j in range(c0, c0 + cs):
                        if (i, j) in grid:
                            problems.append(f"표 {tid} {ri}행: 칸이 겹침 ({i},{j})")
                        grid[(i, j)] = tc
                if tc.get("borderFillIDRef") not in border_ids:
                    problems.append(f"표 {tid}: 칸의 borderFillIDRef={tc.get('borderFillIDRef')} 없음")
        for ri in range(len(trs)):
            cover = {j: grid[(ri, j)] for j in range(colcnt) if (ri, j) in grid}
            if len(cover) != colcnt:
                problems.append(f"표 {tid} {ri}행: 칸 수 {len(cover)} != colCnt={e.get('colCnt')}")
            if sum(int(tc.find(f"{{{HP}}}cellSz").get("width")) for tc in {id(t): t for t in cover.values()}.values()) != width:
                problems.append(f"표 {tid} {ri}행: 칸 폭 합이 표 폭 {width}과 다름")
    for pr in head.iter(f"{{{HH}}}paraPr"):
        if pr.get("tabPrIDRef") not in tab_ids:
            problems.append(f"paraPr {pr.get('id')}의 tabPrIDRef={pr.get('tabPrIDRef')} 없음")
    # 목록 번호: numberings itemCnt, 번호 정의 id 고유, 문단 모양이 잇는 번호 정의 존재
    num_ids = ids_of("numbering")
    for c in head.iter(f"{{{HH}}}numberings"):
        real = len(c.findall(f"{{{HH}}}numbering"))
        if int(c.get("itemCnt")) != real:
            problems.append(f"numberings itemCnt={c.get('itemCnt')} 실제={real}")
    if len(num_ids) != len(set(num_ids)):
        problems.append("numbering id 중복")
    for pr in head.iter(f"{{{HH}}}paraPr"):
        hd = pr.find(f"{{{HH}}}heading")
        if hd is not None and hd.get("type") == "NUMBER" and hd.get("idRef") not in set(num_ids):
            problems.append(f"paraPr {pr.get('id')}의 번호 정의 idRef={hd.get('idRef')} 없음")
    # 글머리표: bullets itemCnt, 글머리표 정의 id 고유, 문단 모양이 잇는 글머리표 정의 존재
    bullet_ids = ids_of("bullet")
    for c in head.iter(f"{{{HH}}}bullets"):
        real = len(c.findall(f"{{{HH}}}bullet"))
        if int(c.get("itemCnt")) != real:
            problems.append(f"bullets itemCnt={c.get('itemCnt')} 실제={real}")
    if len(bullet_ids) != len(set(bullet_ids)):
        problems.append("bullet id 중복")
    for pr in head.iter(f"{{{HH}}}paraPr"):
        hd = pr.find(f"{{{HH}}}heading")
        if hd is not None and hd.get("type") == "BULLET" and hd.get("idRef") not in set(bullet_ids):
            problems.append(f"paraPr {pr.get('id')}의 글머리표 정의 idRef={hd.get('idRef')} 없음")
    # manifest ↔ 파일 일치
    hpf = xml_docs.get("Contents/content.hpf")
    names = {i.filename for i in infos}
    if hpf is not None:
        for it in hpf.iter("{http://www.idpf.org/2007/opf/}item"):
            if it.get("href") not in names:
                problems.append(f"manifest의 {it.get('href')}가 zip에 없음")
        hrefs = {it.get("href") for it in hpf.iter("{http://www.idpf.org/2007/opf/}item")}
        for n in sorted(names):
            if n.startswith("BinData/") and n not in hrefs:
                problems.append(f"{n}가 manifest에 등록되지 않음")
    return problems


def assert_valid(data: bytes) -> None:
    problems = validate_package(data)
    if problems:
        raise InternalValidationError(problems)
