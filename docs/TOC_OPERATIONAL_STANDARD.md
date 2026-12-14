# ALBA ToC — operational standard

Basis: Albanian Legislative Drafting Manual, third edition (2023), Part F, section 4.3 and Appendix M, especially printed pp. 358–365; user-approved seven-column ToC practice (2008/68/EC, 2022/1999, 2010/35/EU in Albanian and English). This is an adaptation, not the literal eight-column bilingual Appendix M model. The user’s 100-rule standard remains applicable.

## Fixed output rules (not AI decisions)
- Seven columns, in order: EU reference; EU text; national act reference; national provision; national text; conformity; remarks.
- Assign each national document a stable 1.1, 1.2, 1.3 etc. key in document order. Upload the main instrument first, followed by other relevant instruments. List full titles and supplied version/draft status in the table header. No full act title in column 3. Keep the same keys for the entire ToC; do not reassign them for each provision.
- Column 4: exact numeric provision reference, e.g. 3.3.a, 49.2; 3.3.a. Retain necessary qualifiers such as Annex, unnumbered paragraph or sentence, and distinguish enacting part from attached regulation. Never fabricate official numbering; bracketed list ordinals are editorial locators only.
- When several acts contribute, group their codes, provision references and texts in the same catalogue order. No repeated act code within a group. Never select all paragraphs simply because the EU and national article numbers match.
- Preserve text from the supplied version, source order and legal hierarchy. Exclude recitals. Separate chapeaux when they contain independently assessable rules; retain required context during assessment without duplicating it in unrelated rows. Include annexes and final/transitional provisions. Preserve tables and figures or disclose unsupported extraction.
- Source text must be quoted, not paraphrased. Translation must be separately checked; preserve numbers, legal modalities and citations. English and Albanian versions must be equivalent. Phase 4 keeps original evidence immutable and translates selected national provisions and act titles in the display layer when their source language differs from the requested language. Translations are reviewed working drafts, not authentic legal texts.
- No national provision after a confirmed N/N/A: use em dashes in columns 3–5, following the user's standard. Unanalysed rows stay empty. Reviewed but unresolved rows retain available evidence and explicitly identify verification need. No invented missing source.

## Legal decision rules
1. Is the provision legally applicable to Albania, taking account of the legal instrument, accession stage, addressee, temporal scope and objective circumstances? If objectively not applicable, N/A with a specific reason. No N/A solely for unavailable evidence or current candidate status.
2. Is the requirement mandatory or optional? For an unused option, N/A only if non-exercise is established; if exercised, test all mandatory conditions. Distinguish EU-institution-only functions from national obligations to apply, notify or cooperate.
3. Identify the smallest sufficient set of national source provisions, including horizontal/sectoral and conflicting provisions. Test each requirement, legal effect, subject, addressee, conditions, exceptions, deadlines, institutional powers and cross-references. Matching wording or numbering is not enough.
4. F only when all applicable legal requirements are covered. A future implementing act or mere delegation to regulate is not evidence of its substantive contents. A valid deferred-accession clause can cover an accession obligation; cite it and explain timing. Legal implementation evidence and practical implementation are distinct.
5. P where national law covers some requirements or contains a material mismatch. N where the relevant corpus has been adequately examined and no legal coverage exists. If the search is incomplete and a gap cannot be substantiated, leave the status unresolved rather than inventing P/N.
6. For regulations/directly applicable decisions, consider pre-accession approximation, national complementary measures and repeal of conflicting/duplicative measures at accession; do not mechanically treat them as directives.
7. Explain the concrete gap in P/N or the specific legal reason in N/A. For F use a dash unless meaningful clarification is needed (deferred application, equivalent route, cross-reference). No generic repeated comments or claims of Commission approval.

## Review and release
- Initial mapping, separate critical review, minimal-evidence recheck for multiple selected provisions. Automated review is not independent human legal verification.
- Retain the distinction between pending and reviewed-unresolved rows. No overall percentage derived mechanically from row counts; overall legal conclusion follows complete analysis of material requirements.
- Current scope is the documents uploaded by the user only. No external legal database lookup or automatic replacement. Versions and completeness require user/legal review.
- Further development: reliable unnumbered paragraphs/sentences and Albanian letter numbering, nested enacting parts and annex tables, whole-corpus semantic retrieval, source-bound national translations, human review and overall assessment. Do not claim these features are fully implemented until tested.

## Phase 2 — structured legal decision engine
- The Full ToC production path extracts individual requirements with exact EU source anchors, then evaluates each against national candidate IDs with exact supporting quotations, and performs a separate critical review.
- The application derives F/P/N/N/A from the validated requirement outcomes. Unresolved requirements, omitted elements identified on review, or material reviewer disagreement block a conclusive row status. A gap cannot be inferred from a shortlist or unconfirmed corpus.
- Requirement-level evidence and reasons are retained in the analysis session; the Word document remains the seven-column format. Invalid structured output does not fall back to the legacy classifier.
- Limits: at most 24 requirements per unit in this stage. Complex units may require further segmentation. Exact quotation checks do not establish legal correctness or prove extraction completeness. The two assessments are automated, not independent human legal verification. Live-model performance must be benchmarked with approved ToCs.

## Phase 4 — bilingual translation
- Controlled English–Albanian terminology is selected according to the source text; inflection and legal context take precedence. No glossary replacement is applied to the original law.
- EU and national display translations undergo structural checks (numbers, list markers, technical identifiers and tab-separated cells) and a separate automated bilingual review for meaning, modality, exceptions and completeness. One bounded retry is allowed on a quality failure.
- Legal assessment continues to use the original source units, their identifiers and exact evidence quotations. Translation is not a basis for changing concordance status. National translation is performed only for selected evidence; reuse it within the same session and language. National act titles are translated once, with original identities retained in the source register.
- A missing or failed required translation cannot be silently substituted by original-language text in the bilingual export. Existing completed rows and a pending assessed row remain available for resumption. Same-language evidence is copied without an AI translation call.
- The reviewer is automated and currently uses the existing model; no claim of authentic or independently certified translation. Long units, complex figures/tables and uncertain source language can still require manual review. Live-model bilingual quality must be benchmarked against expert-reviewed ToCs.
