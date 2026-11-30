"""Core tests. Run: python -m pytest tests/  (or python tests/test_core.py)"""
import os
import tempfile
from pathlib import Path

os.environ["MEINKORPUS_HOME"] = tempfile.mkdtemp(prefix="meinkorpus_test_")

from meinkorpus.core import library, pdfmeta  # noqa: E402
from meinkorpus.core.db import Database  # noqa: E402


def _make_pdf(path: Path, title: str, authors: str, year: int = 2024) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(title)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(60, 780, title)
    c.setFont("Helvetica", 11)
    c.drawString(60, 750, authors)
    c.drawString(60, 735, f"Some University, {year}")
    c.drawString(60, 700, "Abstract")
    c.drawString(60, 685, "We propose a thing that does a thing. " * 6)
    c.drawString(60, 650, "1 Introduction")
    c.drawString(60, 635, "https://doi.org/10.5555/test.123")
    c.showPage()
    c.save()
    return path


def test_roundtrip(tmp_path: Path):
    db = Database(tmp_path / "t.sqlite3")
    pdf = _make_pdf(tmp_path / "a.pdf", "A Great Title About Tutors", "Ada Lovelace, Alan Turing")
    r = library.import_pdf(db, pdf)
    assert r.paper_id and not r.error
    p = db.get_paper(r.paper_id)
    assert p.title == "A Great Title About Tutors"
    assert "Lovelace" in p.authors and "Turing" in p.authors
    assert p.year == 2024
    assert p.doi == "10.5555/test.123"
    assert p.page_count == 1
    assert p.abs_path.exists()

    # duplicate detection by hash
    assert library.import_pdf(db, pdf).skipped

    # tags / lists / status / fts
    db.set_tags(p.id, ["RAG", "tutor"])
    assert db.get_paper(p.id).tags == ["RAG", "tutor"]
    lid = db.create_list("Thesis")
    db.add_to_list(lid, p.id)
    assert [x.id for x in db.list_papers(list_id=lid)] == [p.id]
    db.update_paper(p.id, status="read", notes="hint ladder discussion")
    assert db.get_paper(p.id).read_at
    assert db.list_papers(query="hint ladd")
    assert not db.list_papers(query="nonexistentword")
    assert db.list_papers(tag="rag")  # case-insensitive
    assert db.counts()["read"] == 1

    bib = library.to_bibtex(db.list_papers())
    assert "@article{" in bib and "Lovelace" in bib and "keywords = {RAG, tutor}" in bib

    # highlights with rects + migration-safe columns
    hid = db.add_highlight(p.id, 0, "quote", comment="c", rects=[[1, 2, 3, 4]])
    h = db.highlights_of(p.id)[0]
    assert h["id"] == hid and h["rects"] == [[1, 2, 3, 4]] and h["kind"] == "highlight"

    # removal deletes file
    path = p.abs_path
    library.remove_paper(db, p.id)
    assert not path.exists() and db.get_paper(p.id) is None
    db.close()


def test_importers_exporters(tmp_path: Path):
    from meinkorpus.core import citations, exporters, importers
    db = Database(tmp_path / "t.sqlite3")
    bib = '''@article{k1, title={Alpha Study of Hint Ladders in Tutoring Systems}, author={Doe, Jane and John Smith},
             year={2021}, journal={JLA}, doi={10.1/a}, keywords={hints, tutoring}}
             @inproceedings{k2, title={Beta Paper Building on Alpha Ideas for Retrieval}, author={Roe, Max}, year={2023}}'''
    es = importers.parse_bibtex(bib)
    assert es[0]["authors"] == "Doe, Jane; Smith, John" and es[1]["entry_type"] == "inproceedings"
    st = importers.import_entries(db, es)
    assert st["added"] == 2 and importers.import_entries(db, es)["skipped"] == 2
    ris = "TY  - JOUR\nTI  - Gamma RIS Entry\nAU  - Lee, Ann\nPY  - 2020\nDO  - 10.1/g\nER  - \n"
    assert importers.import_entries(db, importers.parse_ris(ris))["added"] == 1
    csvp = tmp_path / "x.csv"
    csvp.write_text("Title,Authors,Year,Tags,Status\nDelta CSV Row,\"A, B; C, D\",2019,x; y,Read\n", encoding="utf-8")
    assert importers.import_entries(db, importers.parse_csv(csvp))["added"] == 1
    papers = {p.title.split()[0]: p for p in db.list_papers()}
    assert papers["Delta"].status == "read" and papers["Delta"].tags == ["x", "y"]
    assert not papers["Alpha"].file_path  # reference only

    # attaching a PDF whose title matches fills the reference instead of duplicating
    pdf = _make_pdf(tmp_path / "alpha.pdf", "Alpha Study of Hint Ladders in Tutoring Systems", "Jane Doe, John Smith")
    r = library.import_pdf(db, pdf)
    assert r.paper_id == papers["Alpha"].id and db.get_paper(r.paper_id).file_path
    assert db.counts()["all"] == 4

    # citation detection: Beta's text references Alpha
    db.update_paper(papers["Beta"].id, file_path="fake.pdf")
    db.store_text(papers["Beta"].id, ["body", "References\nDoe, J. & Smith, J. (2021). Alpha Study of Hint Ladders in Tutoring Systems. JLA."])
    assert citations.detect(db) == 1 and citations.detect(db) == 0
    assert db.cited_by_counts() == {papers["Alpha"].id: 1}

    # review fields + exports
    db.set_field(papers["Alpha"].id, "Key findings", "ladders work")
    cols, rows = exporters.review_matrix(db, db.list_papers())
    assert "Key findings" in cols and any(r["Key findings"] == "ladders work" for r in rows)
    exporters.export_review_matrix(db, db.list_papers(), tmp_path / "m.xlsx")
    exporters.export_table(db, db.list_papers(), tmp_path / "t.csv")
    assert (tmp_path / "m.xlsx").stat().st_size > 0 and "Alpha" in (tmp_path / "t.csv").read_text(encoding="utf-8-sig")
    assert "TY  - CONF" in exporters.to_ris([papers["Beta"]])
    assert "[[" in exporters.paper_markdown(db, db.get_paper(papers["Alpha"].id))
    exporters.export_backup(db, tmp_path / "b.zip")
    import zipfile
    assert "meinkorpus.json" in zipfile.ZipFile(tmp_path / "b.zip").namelist()

    # nested lists
    a = db.create_list("A"); b = db.create_list("B", parent_id=a); db.add_to_list(b, papers["Alpha"].id)
    assert [p.id for p in db.list_papers(list_id=a)] == [papers["Alpha"].id]
    db.close()


def test_notes_features(tmp_path: Path):
    from meinkorpus.core import notes
    db = Database(tmp_path / "n.sqlite3")
    a = library.add_reference(db, title="Hint Ladders in Tutoring", authors="Doe, Jane; Roe, Max", year=2022)
    b = library.add_reference(db, title="Hint Ladders Revisited", authors="Doe, Jane", year=2022)
    ka, kb = db.get_paper(a).bibkey, db.get_paper(b).bibkey
    assert ka == "doe2022hint" and kb == "doe2022hintb"          # unique keys
    assert db.set_bibkey(b, "doe2022rev") and not db.set_bibkey(a, "doe2022rev")
    text = f"Shown by [@{ka}, p. 3] and @doe2022rev, cf. [-@{ka}] and [@missing]."
    assert notes.cited_keys(text) == [ka, "doe2022rev", "missing"]
    r = notes.resolve_citations(db, text)
    assert "(Doe & Roe, 2022, p. 3)" in r and "Doe (2022)" in r and "(2022)" in r and "?@missing" in r
    lid = db.create_list("Ch2")
    db.add_to_list(lid, a)
    db.set_list_notes(lid, text)
    c = db.add_claim(lid, "Hints help")
    db.set_claim_paper(c, a, "supports", "RCT")
    db.set_claim_paper(c, b, "contradicts")
    kinds = {x["kind"] for x in db.backlinks(a)}
    assert kinds == {"collection", "claim"}
    md = notes.claims_markdown(db, lid)
    assert f"[@{ka}] (RCT)" in md and "[@doe2022rev]" in md
    db.add_highlight(a, 2, "a   quoted\npassage", rects=[[0, 0, 1, 1]])
    h = db.highlights_for_papers([a])[0]
    assert notes.quote_block(h) == f'> "a quoted passage" [@{ka}, p. 3]\n'
    files = notes.export_chapter_bundle(db, lid, tmp_path / "bundle")
    names = {f.name for f in files}
    assert {"Ch2.md", "Ch2.bib", "Ch2_evidence.md", "Ch2_matrix.xlsx"} <= names
    bib = (tmp_path / "bundle" / "Ch2.bib").read_text()
    assert f"@article{{{ka}," in bib and "@article{doe2022rev," in bib   # cited + collection papers
    db.close()


def test_v05_features(tmp_path: Path):
    from meinkorpus.core import citations, notes
    from meinkorpus.core.db import FACETS
    db = Database(tmp_path / "v5.sqlite3")
    a = library.add_reference(db, title="Hint Ladders in Tutoring Systems", authors="Doe, Jane", year=2022)
    b = library.add_reference(db, title="Follow-up Study on Ladders", authors="Roe, Max", year=2024)
    # facets + drafts
    h1 = db.add_highlight(a, 0, "ladders raise persistence by 12%", facet="finding")
    db.add_highlight(a, 1, "n = 40 students, pre-post", facet="method")
    db.add_highlight(a, 1, "scaffold: temporary support", comment="scaffold", facet="concept")
    assert db.facet_counts(a) == {"finding": 1, "method": 1, "concept": 1}
    assert db.facet_counts_all()[a]["method"] == 1
    assert "(p. 1)" in notes.facet_draft(db, a, "finding") and "## Method / data" in notes.summary_draft(db, a)
    # citation context
    db.update_paper(b, file_path="x.pdf")
    db.store_text(b, ["We build on hint ladders (Doe, 2022) which raised persistence.", "References\nDoe, J. (2022). Hint Ladders in Tutoring Systems."])
    assert citations.detect(db) == 1
    assert "Doe, 2022" in db.links_of(a)[0]["context"]
    # questions + SM-2 scheduling
    q = db.add_question(a, "Effect size?", "12%", source_hl=h1)
    assert db.due_count() == 1
    db.review_question(q, 2)
    assert db.due_count() == 0 and db.questions_of(a)[0]["reps"] == 1
    db.review_question(q, 0)
    assert db.questions_of(a)[0]["reps"] == 0 and db.questions_of(a)[0]["interval"] == 1
    # sessions
    sid = db.start_session(a, 0)
    db.end_session(sid, 5, 2)
    assert db.sessions_of(a)[0]["highlights"] == 2 and db.reading_stats()["papers_7d"] == 1
    # memos
    lid = db.create_list("Theme")
    db.add_memo(lid, "first thought")
    assert db.memos_of(lid)[0]["text"] == "first thought"
    assert set(FACETS) == {"finding", "method", "concept", "critique", "relevant"}
    db.close()


def test_ai_pipeline_offline(tmp_path: Path):
    from meinkorpus.ai import index, tasks, verify
    from meinkorpus.ai.config import AIConfig
    from meinkorpus.ai.fake import FakeClient
    from meinkorpus.ai.ollama import AIError, OllamaClient
    import pytest
    with pytest.raises(AIError):
        OllamaClient("example.com")
    with pytest.raises(AIError):
        OllamaClient("10.0.0.5")
    OllamaClient("127.0.0.1"); OllamaClient("localhost"); OllamaClient("::1")
    db = Database(tmp_path / "ai.sqlite3")
    c, cfg = FakeClient(), AIConfig()
    a = library.add_reference(db, title="Hint Ladders Study", authors="Doe, Jane", year=2022)
    db.update_paper(a, file_path="a.pdf")
    db.store_text(a, ["Hint ladders increase persistence by twelve percent. The sample had forty students.", "Limitations include the small sample size."])
    assert index.ensure_indexed(db, c, [a], cfg.embed_model) == 2 and index.is_indexed(db, a, cfg.embed_model)
    hits = index.search(db, c, "persistence hint ladders", cfg.embed_model, [a], top_k=1)
    assert hits and hits[0].page == 0
    r = tasks.ask(db, c, cfg, "What about persistence?", [a])
    sents = verify.check(r.text, r.evidence, {a: db.get_paper(a).bibkey})
    ok, total = verify.summary(sents)
    assert total == 2 and ok == 1                      # the invented sentence is flagged
    assert "fff3cd" in verify.to_html(sents)
    qs = tasks.parse_questions(tasks.suggest_questions(db, c, cfg, db.get_paper(a)).text)
    assert len(qs) == 2 and qs[0][0].startswith("What")
    assert "## Finding" in tasks.structured_summary(db, c, cfg, db.get_paper(a)).text
    cfg.enabled = True; cfg.save(db); assert AIConfig.load(db).enabled
    db.close()


def test_v07_features(tmp_path: Path):
    from meinkorpus.core import cite, dupes, pdfannots
    db = Database(tmp_path / "v7.sqlite3")
    a = library.add_reference(db, title="Scaffolding Hints in Tutoring Systems", authors="Doe, Jane; Roe, Max", year=2024,
                              venue="Journal of Learning Analytics", volume="11", pages="1--20", doi="10.1/x")
    b = library.add_reference(db, title="Scaffolding hints in tutoring systems", authors="Jane Doe", year=2024)
    c = library.add_reference(db, title="Unrelated", authors="Lee, A", year=2020)
    # CSL
    assert cite.html_to_text(cite.format_citation([db.get_paper(a)], "apa", page="3")) == "(Doe & Roe, 2024, p. 3)"
    entry = cite.html_to_text(cite.format_bibliography([db.get_paper(a)], "apa")[0][1])
    assert entry.startswith("Doe, J., & Roe, M. (2024).") and "1–20" in entry
    assert cite.html_to_text(cite.format_bibliography([db.get_paper(a)], "ieee")[0][1]).startswith("[1] J. Doe")
    assert ("apa", "APA 7th") in cite.styles()
    # tasks
    t = db.add_task(a, "Read again", "2020-01-01")
    assert db.task_counts()["overdue"] == 1 and db.papers_with_open_tasks() == [a]
    db.update_task(t, done=1)
    assert db.task_counts()["open"] == 0
    # duplicates + merge
    db.set_tags(b, ["t1"]); db.add_task(b, "verify")
    groups = dupes.find_duplicates(db)
    assert len(groups) == 1 and {p.id for p in groups[0]} == {a, b}
    dupes.merge(db, a, [b])
    assert db.get_paper(b) is None and db.get_paper(a).tags == ["t1"] and db.tasks_of(a)[0]["text"] == "verify"
    # PDF annotations round trip
    pdf = _make_pdf(tmp_path / "x.pdf", "Round Trip Title Here", "Ann Lee")
    r = library.import_pdf(db, pdf)
    pid = r.paper_id
    db.add_highlight(pid, 0, "Round Trip Title Here", comment="imp", facet="finding", color="#ffe066", rects=[[60, 50, 200, 16]])
    out = tmp_path / "annot.pdf"
    assert pdfannots.export_into(db, pid, db.get_paper(pid).abs_path, out) == 1
    ann = pdfannots.read_annotations(out)
    assert ann and ann[0]["kind"] == "highlight" and "Round Trip" in ann[0]["text"] and "[Finding / claim] imp" == ann[0]["comment"]
    assert pdfannots.import_into(db, pid, out) == 0   # identical rects -> no duplicate
    db.close()


def test_references_and_hybrid_search(tmp_path: Path):
    from meinkorpus.ai import index
    from meinkorpus.ai.config import AIConfig
    from meinkorpus.ai.fake import FakeClient
    from meinkorpus.core import references
    db = Database(tmp_path / "r.sqlite3")
    a = library.add_reference(db, title="Citing Paper About Tutors", authors="Roe, Max", year=2025)
    db.update_paper(a, file_path="x.pdf")
    b = library.add_reference(db, title="Help Helps, But Only So Much: Research on Help Seeking with Intelligent Tutoring Systems",
                              authors="Aleven, Vincent", year=2016)
    body = "Intro text. Of 295 enrolled students, 203 consented. More text about tutoring and hints.\n"
    refs = ("References\n[1] Vincent Aleven, Ido Roll, and Kenneth R. Koedinger. 2016. Help Helps, But Only So Much: Research on Help "
            "Seeking with Intelligent Tutoring Systems. International Journal of Artificial Intelligence in Education 26, 1 (2016), 205–223. "
            "doi:10.1007/s40593-015-0089-1\n[2] David Wood, Jerome S. Bruner, and Gail Ross. 1976. The Role of Tutoring in Problem Solving. "
            "Journal of Child Psychology and Psychiatry 17, 2 (1976), 89–100.\n")
    db.store_text(a, [body, refs])
    assert references.extract_for_paper(db, a) == 2
    rs = references.refs_of(db, a)
    assert rs[0]["matched_id"] == b and rs[0]["doi"] == "10.1007/s40593-015-0089-1"
    assert rs[1]["authors"].startswith("Wood, David") and rs[1]["title"] == "The Role of Tutoring in Problem Solving"
    assert rs[1]["venue"].startswith("Journal of Child Psychology")
    works = references.cited_works(db, only_missing=True)
    assert len(works) == 1 and works[0]["n"] == 1
    pid = references.promote(db, works[0]["work_key"])
    assert db.get_paper(pid).title == "The Role of Tutoring in Problem Solving" and not db.get_paper(pid).file_path
    assert any(l["to_id"] == pid for l in db.all_links())
    # hybrid search finds an exact number the embedding would miss
    c, cfg = FakeClient(), AIConfig()
    index.ensure_indexed(db, c, [a], cfg.embed_model)
    hits = index.search(db, c, "how many students were enrolled", cfg.embed_model, [a], top_k=2)
    assert any("295" in h.text for h in hits)
    db.close()


def test_no_network_imports():
    """The app must never import networking modules."""
    import ast
    banned = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "ssl", "ftplib", "smtplib", "websocket"}
    root = Path(__file__).resolve().parents[1] / "meinkorpus"
    for f in root.rglob("*.py"):
        if f.name == "ollama.py" and f.parent.name == "ai":
            src = f.read_text(encoding="utf-8")
            assert "is_loopback" in src and "ALLOWED_HOSTS" in src, "loopback guard missing"
            continue   # the one sanctioned client, guarded to 127.0.0.1 / localhost
        if f.name == "lookup.py" and f.parent.name == "core":
            src = f.read_text(encoding="utf-8")
            assert "HOSTS = (" in src and "if not enabled(db)" in src, "opt-in guard missing"
            continue   # opt-in metadata lookup: off by default, host-whitelisted
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in banned, f"{f}: imports {n}"
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for n in names:
                    assert "QtNetwork" not in n and "QtWebEngine" not in n


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))


def test_review_flow_and_kappa(tmp_path, monkeypatch):
    monkeypatch.setenv("MEINKORPUS_HOME", str(tmp_path))
    from meinkorpus.core import review
    from meinkorpus.core.library import add_reference
    db = Database(tmp_path / "t.sqlite3")
    lid = db.create_list("SR")
    ids = [add_reference(db, title=f"Paper {i} about tutors", authors=f"Auth{i}, A.", year=2020 + i) for i in range(4)]
    for i in ids:
        db.add_to_list(lid, i)
    proj = review.create_project(db, lid, "q")
    pid = proj["id"]
    assert len(review.rows(db, pid)) == 4
    review.add_search(db, pid, database="Scopus", query="x", date="2026-01-01", hits=50, imported=40, duplicates=4)
    # paper 0: include three times -> included; paper 1: excluded at title/abstract; paper 2: excluded at full text
    for _ in range(3):
        review.decide(db, pid, ids[0], True)
    review.decide(db, pid, ids[1], False, "Language")
    review.decide(db, pid, ids[2], True)
    review.decide(db, pid, ids[2], False, "No empirical data")
    f = review.flow(db, pid)
    assert (f.identified_db, f.duplicates, f.screened, f.excluded_ta, f.fulltext, f.included) == (40, 4, 4, 1, 2, 1)
    assert f.excluded_ft == {"No empirical data": 1}
    svg = review.prisma_svg(f, "SR")
    assert "n = 40" in svg and "Studies included in review (n = 1)" in svg
    # second reviewer agrees on 0 and 1, disagrees on 2
    csv_text = "paper_id,decision\n%d,include\n%d,exclude\n%d,include\n" % (ids[0], ids[1], ids[2])
    a = review.import_second_csv(db, pid, csv_text)
    assert a["n"] == 3 and a["agree"] == 2 and len(a["conflicts"]) == 1
    assert -1.0 <= a["kappa"] <= 1.0
