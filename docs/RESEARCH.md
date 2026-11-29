# MeinKorpus – Research grounding (Forschungsgrundlage)

Stand: 2026-11-26. Purpose: anchor MeinKorpus's design in published research on scholarly reading, annotation, sensemaking, synthesis and AI-assisted reading, and derive what to integrate, what to avoid, and what to evaluate.

## 1. Research strands and key findings

### 1.1 Active reading (HCI, since 1998)
- Schilit, Golovchinsky & Price (CHI 1998) "Beyond Paper: Supporting Active Reading with Free Form Digital Ink Annotations" – founding work: annotation is part of reading, not an add-on.
- Tashman & Edwards (CHI 2011) "Active Reading and Its Discontents" – readers juggle several documents, lose annotations across copies/devices, organise ad hoc; software should keep annotations anchored to the document and reusable.
- Obendorf (2003) – comparative study of annotation interfaces: the interface shapes which annotations get made; keep annotation friction minimal.
- Educational research (Landmark College, Bean "Engaging Ideas"): active reading = questioning, chunking, highlighting, marginal notes, paraphrasing/summarising in own words, diagramming connections. Reading and writing are coupled.
- Learning-science evidence (Dunlosky et al. 2013, "Improving Students' Learning With Effective Learning Techniques"): highlighting and rereading have LOW utility for retention; practice testing, distributed practice, elaboration have HIGH utility. Highlights are raw material, not learning.
- CASRAI guide (note-taking methods for researchers): "annotations and highlights are the raw material, not the note"; a literature note in your own words answers *why* it mattered; charting (pre-defined columns per study) doubles as an extraction table for literature reviews.

### 1.2 Augmented reading interfaces (Semantic Reader project, AI2/UW/CMU, 2021–2024)
Semantic Reader project: 10 research prototypes, usability studies with 300+ participants; five opportunity areas: Discovery, Efficiency, Comprehension, Synthesis, Accessibility (Lo et al., CACM 2024).
- ScholarPhi (Head et al., CHI 2021): just-in-time, position-sensitive definitions of terms/symbols; study with 27 researchers: questions answered in significantly less time while viewing less of the paper.
- Scim (Fok et al., IUI 2023 / TiiS 2024): faceted automatic highlights (objective, novelty, method, result), evenly distributed, density configurable; in-lab + 2-week diary study; deployed on 521k papers. Noted tensions: automated highlights can bias attention; readers want control over density.
- CiteRead (Rachatasumrit et al., IUI 2022): localised commentary from citing papers inside the paper; 12 scientists: better comprehension and retention of follow-on work than a plain list.
- CiteSee (Chang et al., CHI 2023): personalised citation annotations using the reader's own reading history/library – inline citations account for ~1 in 5 paper discoveries during active research (King et al. 2009).
- Paper Plain (August et al., 2022): key-question index + answer gists + plain-language summaries; lower perceived difficulty without loss in comprehension.
- ReaderQuizzer (2023): just-in-time learning questions on papers → deeper understanding (retrieval practice applied to reading).
- Traceable Text (2024): AI summaries with phrase-level provenance links to source passages; enables critical examination of generated text.
- Open resources: PaperMage (PDF processing), PaperCraft (reader UI components).

### 1.3 Sensemaking and scholarly synthesis (CMU Kittur group, UW)
- Pirolli & Card (1995/2005) information foraging and the sensemaking loop; Russell et al. "cost structure of sensemaking": the bottleneck is representation construction, not search.
- Threddy (Kang et al., UIST 2022): clip citation-context patches from papers *in situ* and assemble personal "threads"; reduces context-switching cost of harvesting and assembling.
- Synergi (Kang et al., UIST 2023): mixed-initiative – user seed threads + citation graph + LLM-generated, inspectable outlines; experts rated Synergi outlines most helpful vs manual clipping (Threddy) and pure chatbot. Design lesson: top-down LLM output must be editable/iterable; bottom-up is costly.
- Passages, Relatedly, Idea Traces (2025/26): reuse of clipped text across contexts; threading "accretive" content across papers.
- Liu, Kittur & Myers (CSCW 2021) "To Reuse or Not To Reuse": judging relevance, trustworthiness, thoroughness of others' summarised knowledge needs provenance.
- Chan et al. (2024) "Steps Towards an Infrastructure for Scholarly Synthesis": synthesis needs artifacts at the level of **claims, evidence and rhetorical relations** (discourse graph), not whole papers; literature reviews in dissertations are frequently weak at synthesis (Boote & Beile 2005; Lovitts 2007).
- HiPaper (2025/26): human-AI literature triage and sensemaking.

### 1.4 Argumentation / literature-review methodology
- Argument mapping (Rationale, Dialectical Map/DMap – Niu & Nesbit, SFU; Kialo): claim ↔ supporting/opposing evidence with *warrants*; scoping review (Frontiers in Education 2025) finds potential for critical thinking and writing, but robust empirical evidence still scarce.
- Literature-review frameworks (TQR 2020 "Adapting practices from qualitative research"): keep a literature-review diary and analytic memos throughout; use theoretical keywords; stage the process (scoping → mapping → synthesis).
- Library guidance (UNR, Walden): topic matrix / synthesis matrix; folders per review section; standardised note templates including an explicit "how is this relevant to me" field.
- Zettelkasten-style practice for PhDs: one idea per note, linked by concept rather than by paper; weekly linking review.

### 1.5 Reference-management tools (what exists, where they fail)
- Comparative analyses (Panda 2023; Krishnamurthy et al. 2024; Fernández & Peset 2015 review): Zotero/Mendeley/EndNote/Citavi/Paperpile/RefWorks – strong at capture and citing; weak evidence base on usability; Citavi unique in combining references, task planning and knowledge organisation (knowledge items/quotations).
- SLR-tool survey (Bolaños et al. 2024, "AI for Literature Reviews"): tools underused; researchers fall back to Excel + reference manager; reasons for abandoning tools: poor usability (43%), insufficient functionality (37%), incompatibility with workflow (37%).
- GAVIN study (2021): PhD students' note-taking on papers – notes must be anchored to passages; voice/implicit capture explored.

### 1.6 LLM-assisted reading – benefits and risks
- TreeReader (2025) formative study with graduate researchers: pain points = information targeting (much of a paper is familiar background), need for hierarchical access; attitudes to LLMs in high-stakes tasks are cautious.
- PaperHelper (2025): knowledge-based QA; hallucination is the central limitation; hybrid retrieval needed.
- PaperAsk benchmark (2025): measurable citation hallucination even in retrieval-backed systems; users perceive answers as grounded when sources are cited – which is exactly the risk.
- PaperTrail (2026): claim–evidence interface showing *unsupported* answer claims and omitted papers; scholarly work under time pressure prevents acting on scepticism unless the UI makes provenance visible.
- Legal RAG study (Stanford 2024): "near-zero hallucination" claims overstated; 17–33% hallucination in commercial RAG tools.
- Calibrated trust study (2025, n=192): hallucination experiences shift trust unevenly; interfaces must support verification, not just disclaimers.
- Chen (2024) Claude as reading companion in graduate courses: comprehension/engagement gains, but overreliance risk.
- Know Your Audience (2024): no single ideal summary for all readers; adapt to reader goal.

## 2. Design principles derived for MeinKorpus

P1 Annotation is reading. Highlights/notes stay anchored to the PDF position, are reusable elsewhere (evidence pane, quotes with page) and never locked in (Markdown/JSON export). [1.1, 1.3]

P2 Highlights are raw material, not knowledge. Every highlight should have a low-friction path to an own-words note (comment, summary template, review fields). Nudge, don't force. [Dunlosky; CASRAI]

P3 Synthesis happens at claim level. The unit of synthesis is the claim with supporting/contradicting evidence and a warrant, not the paper. The Claims board = a personal discourse graph. [Chan 2024; DMap]

P4 Representation building must be cheap. Matrix (charting), collections, evidence lists reduce the "cost structure of sensemaking". Keep bottom-up editing primary; any automation produces editable drafts. [Russell; Synergi]

P5 Reading is non-linear and goal-directed. Support information targeting: section outline, find, faceted highlights. [Scim, TreeReader, Paper Plain]

P6 Citations are discovery. In-library citation links and "cited by" mirror CiteSee's finding that inline citations drive ~20% of discoveries; keep it personal (own library) and offline. [CiteSee, CiteRead]

P7 Retention needs retrieval practice, not rereading. Self-test questions per paper, spaced review. [Dunlosky; ReaderQuizzer]

P8 AI output must be verifiable and secondary. Every generated sentence links to source passages (Traceable Text, PaperTrail); unsupported claims flagged; outputs land as drafts the user edits; never auto-written; strictly local. [1.6]

P9 Fit the workflow or be abandoned. Export to the tools people actually write in (Word/LaTeX via pandoc, Excel, Obsidian); import from Zotero; avoid lock-in. [Bolaños 2024]

P10 Keep a process memory. Literature-review diary/memos per collection and per-session reading log. [TQR 2020]

## 3. Mapping of principles to features

| Principle | Feature |
|---|---|
| P1 | position-anchored highlights, sticky notes, evidence pane, PDF annotation import/export, Markdown/JSON export |
| P2 | own-words nudge, summary template, "draft from highlights" into review fields |
| P3 | Claims board with stance + warrant, claims table export, claim check (AI) |
| P4 | review matrix, collections, chapter bundle, evidence by facet |
| P5 | PDF outline, find-in-PDF, semantic facets 1–5 |
| P6 | citation detection + context, reference extraction, cited-works view, graph with external works |
| P7 | self-test questions, spaced review queue, reading log |
| P8 | loopback-only Ollama, hybrid retrieval, provenance check (red/yellow), citation repair, verbatim quote check, drafts only |
| P9 | BibTeX/RIS/CSL/Excel/Markdown/pandoc exports, Zotero/BibTeX/RIS/CSV import, duplicate finder, tasks |
| P10 | memos per collection, reading sessions |

## 4. Evaluation plan
- Formative: 5–8 doctoral researchers, think-aloud on three tasks: (a) read & annotate a paper, (b) build a claim with evidence across 3 papers, (c) produce a chapter bundle. Measures: task time, SUS, NASA-TLX, interview.
- Instrumented longitudinal diary study (2–4 weeks, like Scim): local usage log (opt-in, offline) – highlights per paper, notes per highlight (P2), claims created, matrix fill rate.
- Comparison: MeinKorpus vs Zotero+Word on the synthesis task (quality rated blind by two supervisors; cf. Synergi expert rating).
- AI module: provenance verification study – do users detect unsupported statements with/without passage links (PaperTrail design); trap-question protocol (retrieval vs generation vs hedging failures).
- Publication targets: ECTEL / JOTED (educational-technology angle), CHI LBW or IUI (interface), GMW/DELFI (DE community).

## 5. Key references
- Schilit, Golovchinsky, Price (1998). Beyond Paper. CHI.
- Tashman & Edwards (2011). Active Reading and Its Discontents. CHI.
- Dunlosky et al. (2013). Improving Students' Learning With Effective Learning Techniques. PSPI.
- Head et al. (2021). ScholarPhi. CHI. doi:10.1145/3411764.3445648
- Rachatasumrit et al. (2022). CiteRead. IUI. doi:10.1145/3490099.3511162
- Kang et al. (2022). Threddy. UIST. arXiv:2208.03455
- Chang et al. (2023). CiteSee. CHI. arXiv:2302.07302
- Fok et al. (2023/2024). Scim. IUI / ACM TiiS. doi:10.1145/3665648
- Kang, Wu, Chang, Kittur (2023). Synergi. UIST. doi:10.1145/3586183.3606759
- Lo et al. (2024). The Semantic Reader Project. CACM. doi:10.1145/3659096
- August et al. (2022). Paper Plain. arXiv:2203.00130
- Chan et al. (2024). Steps Towards an Infrastructure for Scholarly Synthesis. arXiv:2407.20666
- Liu, Kittur, Myers (2021). To Reuse or Not To Reuse. CSCW.
- Bolaños et al. (2024). AI for Literature Reviews: Opportunities and Challenges. arXiv:2402.08565
- Panda (2023). Reference Management Software… Comparative Analysis. SSRN 4438825
- Traceable Text (2024). arXiv:2409.13099
- PaperTrail (2026). arXiv:2602.21045
- PaperAsk (2025). arXiv:2510.22242
- TreeReader (2025). arXiv:2507.18945
- Magesh et al. (2024). Hallucination-Free? AI legal research tools. Stanford.
- Niu & Nesbit – Dialectical Map (SFU); Frontiers in Education (2025) scoping review on argument visualisation.
