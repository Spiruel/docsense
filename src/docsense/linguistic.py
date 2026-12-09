"""Psycholinguistic comprehension-load analyzer grounded in arXiv:2610.29162.

Measures the six human-comprehension load features from Clark, Martin & Mahowald (2026):
  1. Length-standardized syntactic dependency distance (working-memory strain)
  2. Unusual / low-frequency word combinations (n-gram surprisal)
  3. Reduced object-relative clauses (omitted 'that'/'which' on object relatives)
  4. Stacked noun compounds (3+ nominal modifiers before a head noun)
  5. Denominal verbs (nouns compressed into dense predicates, e.g. 'surfaces', 'sunsets')
  6. Inanimate subjects with animate verbs (argument-structure animacy mismatch)

Also reports vague/abstract phrasing (DS106) as a low-severity Efficiency hint rather
than treating DocSense as an AI detector.

Runs fast in pure Python by default; automatically upgrades to exact Universal
Dependencies parsing (normalized MDD, compound chains, object acl:relcl, POS-tagged
denominal verbs, nsubj animacy) and Zipf frequency scoring when optional `spacy`
(`en_core_web_sm`) and `wordfreq` are installed.
"""

from __future__ import annotations

import re
from functools import lru_cache

from docsense.config import DocSenseConfig
from docsense.lexicon import (
    ANIMATE_METAPHOR_VERBS,
    COMMON_TECH_BIGRAMS,
    COMMON_TECH_VOCAB,
    COMMON_VERBS,
    DENOMINAL_VERBS,
    FUNCTION_WORDS,
    INANIMATE_SUBJECT_NOUNS,
)
from docsense.models import Dimension, Finding, LinguisticMetrics, Severity
from docsense.parser import ProseBlock


@lru_cache(maxsize=1)
def _load_spacy():  # type: ignore[no-untyped-def]
    try:
        import spacy

        return spacy.load("en_core_web_sm")
    except Exception:
        return None


@lru_cache(maxsize=1)
def _load_wordfreq():  # type: ignore[no-untyped-def]
    try:
        from wordfreq import zipf_frequency

        return zipf_frequency
    except Exception:
        return None


_NOUN_SUFFIXES = (
    "tion",
    "sion",
    "ment",
    "ness",
    "ity",
    "ance",
    "ence",
    "ship",
    "ism",
    "er",
    "or",
    "ist",
    "ure",
    "age",
    "al",
    "ics",
)

# Feature #6: Inanimate subjects paired with animate/agentive verbs (arXiv:2610.29162)
_INANIMATE_SUBJECTS = (
    r"(?:the|this|each|every|our|a|an)\s+"
    r"(?:[a-z]+\s+){0,2}"
    r"(?:pipeline|module|service|system|architecture|framework|layer|component|"
    r"engine|handler|manager|controller|processor|wrapper|interface|workflow|"
    r"mechanism|abstraction|infrastructure|platform|harness|endpoint|schema|"
    r"codebase|repository|tool|cli|script|function|class|method|config|configuration|data)"
)
_ANIMATE_VERBS = (
    r"(?:facilitates?|orchestrates?|empowers?|leverages?|spearheads?|champions?|"
    r"navigates?|harnesses?|streamlines?|decides?|chooses?|expects?|assumes?|"
    r"knows?|remembers?|believes?|understands?|thinks?|wants?|refuses?|prefers?|"
    r"suggests?|insists?|demands?|learns?|seeks?\s+to|aims?\s+to|tries?\s+to|"
    r"intelligently\s+[a-z]+s?|seamlessly\s+[a-z]+s?|gracefully\s+[a-z]+s?)"
)
_INANIMATE_AGENT_RE = re.compile(
    rf"\b({_INANIMATE_SUBJECTS})\s+({_ANIMATE_VERBS})\b",
    re.IGNORECASE,
)

# Feature #5: Denominal verbs in unambiguous verb contexts (never noun uses like "attack surface")
_DENOM_BASE = (
    r"surface|sunset|action|architect|baseline|operationalize|productize|"
    r"incentivize|champion|spearhead|leverage|onboard|impact"
)
_DENOM_INFLECTED = (
    r"surfaces|surfaced|sunsets|sunsetted|actions|actioned|architects|architected|"
    r"baselines|baselined|operationalizes|operationalized|productizes|productized|"
    r"incentivizes|incentivized|champions|championed|spearheads|spearheaded|"
    r"leverages|leveraged|onboards|onboarded|impacts|impacted"
)
_DENOMINAL_VERB_RE = re.compile(
    rf"\b(?:(?:to|will|can|could|should|must|may|might|does|doesn't|don't)\s+({_DENOM_BASE})\b"
    rf"|(?:it|this|that|they|we|you|which|who)\s+({_DENOM_INFLECTED})\b)",
    re.IGNORECASE,
)

# Low-severity Efficiency clarity hints (vague/abstract wording, not an AI detector)
_VAGUE_ABSTRACT_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\bfacilitates?\s+the\s+(\w+)\s+of\b", re.IGNORECASE),
        "Replace 'facilitates the X of' with a direct verb (e.g. 'converts', 'runs', 'loads').",
        "Abstract nominalization adds words without adding meaning.",
    ),
    (
        re.compile(r"\butilizes?\b", re.IGNORECASE),
        "Replace 'utilize(s)' with 'use(s)'.",
        "'Use' is shorter, more direct, and means the same thing.",
    ),
    (
        re.compile(r"\bcomprehensive\b", re.IGNORECASE),
        "State specifically what is covered instead of calling it 'comprehensive'.",
        "Vague adjectives inflate prose without informing the developer.",
    ),
    (
        re.compile(r"\bseamless(?:ly)?\b", re.IGNORECASE),
        "Drop 'seamless(ly)' or state the concrete behaviour.",
        "Marketing-style adverbs add noise without specifying behaviour.",
    ),
    (
        re.compile(r"\brobust\b", re.IGNORECASE),
        "Explain the specific failure mode or guarantee instead of 'robust'.",
        "Concrete guarantees help developers far more than generic adjectives.",
    ),
    (
        re.compile(r"\borchestrates?\b", re.IGNORECASE),
        "Replace 'orchestrate(s)' with 'runs', 'coordinates', or 'calls'.",
        "Direct action verbs are faster to parse than metaphorical ones.",
    ),
    (
        re.compile(r"\bstreamlines?\b", re.IGNORECASE),
        "Replace 'streamline(s)' with what it actually simplifies or removes.",
        "Specific verbs communicate behaviour better than vague claims.",
    ),
    (
        re.compile(r"\bdelves?\s+into\b", re.IGNORECASE),
        "Replace 'delves into' with 'explains' or 'covers'.",
        "Direct verbs are clearer in technical documentation.",
    ),
    (
        re.compile(r"\bin\s+order\s+to\b", re.IGNORECASE),
        "Replace 'in order to' with 'to'.",
        "Shorter phrasing with identical meaning.",
    ),
    (
        re.compile(r"\bserves?\s+as\s+(?:a|an|the)\b", re.IGNORECASE),
        "Replace 'serves as a' with 'is a' or 'acts as'.",
        "Direct linking verbs cut unnecessary words.",
    ),
    (
        re.compile(
            r"\bprovides?\s+(?:a\s+)?(?:mechanism|capability|functionality)\s+(?:for|to)\b",
            re.IGNORECASE,
        ),
        "State directly what the user or code can do.",
        "Removes wrapper phrasing around the actual capability.",
    ),
    (
        re.compile(
            r"\bcorresponding\s+\w+\s+(?:structures?|representations?|artifacts?)\b",
            re.IGNORECASE,
        ),
        "Name the concrete type or format instead of 'corresponding ... structures'.",
        "Abstract noun phrases force readers to guess the real data shape.",
    ),
]

_REDUCED_RELATIVE_RE = re.compile(
    r"\b(?:the|a|an|this|that|these|those)\s+([a-z]{3,})\s+"
    r"(?:the|a|an|this|our|your|each)\s+([a-z]{3,})\s+"
    r"([a-z]{3,}(?:s|ed|es))\b",
    re.IGNORECASE,
)

_IRREGULAR_PARTICIPLES = (
    "built|sent|written|read|run|made|taken|given|found|kept|held|shown|drawn|"
    "driven|chosen|broken|spoken|stored|loaded|parsed|called|passed|returned|"
    "created|updated|deleted|configured|deployed|executed|handled|processed|"
    "generated|validated|verified|checked|installed|mounted|linked|mapped|scored"
)
_PASSIVE_RE = re.compile(
    rf"\b(?:is|are|was|were|be|been|being)\s+(?:[a-z]+ly\s+)?(?:[a-z]+ed|{_IRREGULAR_PARTICIPLES})\b",
    re.IGNORECASE,
)

_CLAUSE_MARKERS_RE = re.compile(
    r"\b(?:which|that|who|whom|whose|although|though|whereas|while|because|since|"
    r"unless|until|whenever|wherever|whether|provided\s+that|assuming\s+that)\b|[;:]",
    re.IGNORECASE,
)
_PARENTHETICAL_RE = re.compile(r"\([^()]{4,}\)")
_APPOSITIVE_RE = re.compile(
    r",\s+(?:which|who|where|when|while|although|though)\b[^,.;!?]{8,},", re.IGNORECASE
)
_ABBREV_RE = re.compile(r"\b(?:e\.g|i\.e|etc|vs|cf|fig|eq|no|dr|mr|ms|v\d+)\.", re.IGNORECASE)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`\"'(])")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'-]*")


def _split_sentences(text: str) -> list[str]:
    protected = _ABBREV_RE.sub(lambda m: m.group(0).replace(".", "<DOT>"), text)
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", protected)
    raw_sents = _SENT_SPLIT_RE.split(protected.strip())
    return [s.replace("<DOT>", ".").strip() for s in raw_sents if s.strip()]


def _count_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w or len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    vowels = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(vowels))


def _flesch_reading_ease(words: list[str], sentence_count: int) -> float:
    if not words or sentence_count <= 0:
        return 100.0
    total_syllables = sum(_count_syllables(w) for w in words)
    wps = len(words) / sentence_count
    spw = total_syllables / len(words)
    return max(0.0, min(100.0, 206.835 - 1.015 * wps - 84.6 * spw))


def _expected_mdd(sent_len: int) -> float:
    """Baseline English Mean Dependency Distance for a sentence of length `sent_len`."""
    return 1.35 + 0.055 * max(3, sent_len)


def _is_likely_noun_modifier(token: str) -> bool:
    low = token.lower()
    if "'" in low or "’" in low:
        return False
    if len(low) <= 2 or low in FUNCTION_WORDS or low in COMMON_VERBS:
        return False
    if low.endswith("ly"):
        return False
    return not (low.endswith("ed") and len(low) > 5)


def _find_stacked_noun_compounds_heuristic(sentence: str, min_len: int = 4) -> list[str]:
    chunks = re.split(r"[,;:()\[\]—–/]", sentence)
    hits: list[str] = []
    for chunk in chunks:
        raw_tokens = _WORD_RE.findall(chunk)
        run: list[str] = []
        for tok in raw_tokens:
            if tok == "CODEREF" or (tok.isupper() and len(tok) <= 5):
                if len(run) >= min_len:
                    hits.append(" ".join(run))
                run = []
                continue
            if _is_likely_noun_modifier(tok):
                run.append(tok)
            else:
                if len(run) >= min_len:
                    hits.append(" ".join(run))
                run = []
        if len(run) >= min_len:
            hits.append(" ".join(run))

    filtered: list[str] = []
    for phrase in hits:
        words = phrase.split()
        cap_count = sum(1 for w in words[1:] if w[0].isupper())
        if cap_count >= len(words) - 1:
            continue
        has_nominal = any(w.lower().endswith(_NOUN_SUFFIXES) for w in words)
        if has_nominal or len(words) >= min_len + 1:
            filtered.append(phrase)
    return filtered


def _extract_spacy_features(
    doc, min_compound_len: int
) -> tuple[float, float, list[str], list[str], list[str], list[str]]:
    """Extract exact Universal Dependencies features from a spaCy Doc (arXiv:2610.29162)."""
    non_punct = [tok for tok in doc if not tok.is_punct]
    dists = [abs(tok.i - tok.head.i) for tok in non_punct if tok.head != tok]
    mdd = sum(dists) / len(dists) if dists else 1.5
    norm_mdd = mdd / _expected_mdd(len(non_punct))

    # Stacked noun compounds
    compounds: list[str] = []
    run: list[str] = []
    for tok in doc:
        if tok.text == "CODEREF":
            if len(run) >= min_compound_len:
                compounds.append(" ".join(run))
            run = []
            continue
        if tok.pos_ in ("NOUN", "PROPN") and (
            tok.dep_ == "compound" or (run and tok.head.i in range(tok.i - len(run), tok.i + 2))
        ):
            run.append(tok.text)
        else:
            if len(run) >= min_compound_len:
                compounds.append(" ".join(run))
            run = [tok.text] if tok.pos_ in ("NOUN", "PROPN") and tok.dep_ == "compound" else []
    if len(run) >= min_compound_len:
        compounds.append(" ".join(run))

    # Reduced OBJECT relative clauses (relcl without relative pronoun AND with its own nsubj)
    reduced_relatives: list[str] = []
    for tok in doc:
        if tok.dep_ in ("relcl", "acl:relcl"):
            has_rel_pron = any(
                c.tag_ in ("WDT", "WP", "WP$") or c.dep_ == "mark" for c in tok.children
            )
            has_own_nsubj = any(c.dep_ in ("nsubj", "nsubjpass") for c in tok.children)
            if not has_rel_pron and has_own_nsubj and tok.head.pos_ in ("NOUN", "PROPN"):
                span = doc[max(0, tok.head.i - 1) : min(len(doc), tok.i + 2)].text
                reduced_relatives.append(span)

    # Denominal verbs (POS-verified VERB with lemma in DENOMINAL_VERBS)
    denominal_hits: list[str] = [
        tok.text for tok in doc if tok.pos_ == "VERB" and tok.lemma_.lower() in DENOMINAL_VERBS
    ]

    # Inanimate subject with animate/agentive verb
    inanimate_agents: list[str] = []
    for tok in doc:
        if (
            tok.dep_ == "nsubj"
            and tok.lemma_.lower() in INANIMATE_SUBJECT_NOUNS
            and tok.head.lemma_.lower() in ANIMATE_METAPHOR_VERBS
        ):
            inanimate_agents.append(f"{tok.text} {tok.head.text}")

    return mdd, norm_mdd, compounds, reduced_relatives, denominal_hits, inanimate_agents


def _estimate_clause_depth(sentence: str) -> int:
    markers = len(_CLAUSE_MARKERS_RE.findall(sentence))
    parens = len(_PARENTHETICAL_RE.findall(sentence))
    commas = sentence.count(",")
    return 1 + markers + parens + (commas // 2)


def _estimate_dependency_metrics(sentence: str, words: list[str]) -> tuple[float, float]:
    """Estimate (raw_mdd, length_standardized_mdd) using structural embedding cues.

    Separates tangled center-embedded sentences (parentheticals, appositive clauses,
    nested subordinators) from clear right-branching sentences of the same length.
    """
    n = len(words)
    if n <= 4:
        return 1.5, 0.9

    expected = _expected_mdd(n)
    # Count words trapped inside center-embedded parentheticals & appositives
    embedded_words = 0
    for m in _PARENTHETICAL_RE.finditer(sentence):
        embedded_words += len(_WORD_RE.findall(m.group(0)))
    for m in _APPOSITIVE_RE.finditer(sentence):
        embedded_words += len(_WORD_RE.findall(m.group(0)))

    subordinators = len(_CLAUSE_MARKERS_RE.findall(sentence))
    # Right-branching sentences with 0-1 clauses stay near baseline (~0.92..1.02);
    # center-embedded spans & stacked subordinators push norm_mdd > 1.15.
    embed_ratio = embedded_words / max(1, n)
    norm_mdd = 0.90 + embed_ratio * 1.1 + max(0, subordinators - 1) * 0.14
    norm_mdd = min(2.2, max(0.75, norm_mdd))
    raw_mdd = norm_mdd * expected
    return raw_mdd, norm_mdd


def _truncate(text: str, limit: int = 120) -> str:
    clean = " ".join(text.replace("CODEREF", "`…`").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def analyze_linguistics(
    blocks: list[ProseBlock],
    file_path: str,
    config: DocSenseConfig,
) -> tuple[LinguisticMetrics, list[Finding]]:
    """Run all psycholinguistic comprehension-load checks over prose blocks."""
    metrics = LinguisticMetrics()
    findings: list[Finding] = []

    if not blocks:
        return metrics, findings

    nlp = _load_spacy()
    zipf_fn = _load_wordfreq()
    metrics.nlp_backend = "spacy" if nlp is not None else "heuristic"

    all_words: list[str] = []
    sent_lengths: list[int] = []
    dep_spans: list[float] = []
    norm_dep_spans: list[float] = []
    unusual_bigrams = 0
    total_bigrams = 0

    for block in blocks:
        block_words = [w for w in _WORD_RE.findall(block.text) if w != "CODEREF"]
        if not block_words:
            continue

        if block.kind == "paragraph":
            metrics.paragraph_count += 1
            if len(block_words) > config.max_paragraph_words:
                metrics.wall_of_text_paragraphs += 1
                findings.append(
                    Finding(
                        rule_id="DS107",
                        dimension=Dimension.READABILITY,
                        severity=Severity.WARNING,
                        file_path=file_path,
                        line=block.line,
                        message=(
                            f"Dense paragraph ({len(block_words)} words; "
                            f"target <= {config.max_paragraph_words})."
                        ),
                        excerpt=_truncate(block.text),
                        suggestion="Split into 2–3 shorter paragraphs or a scannable bullet list.",
                        why="Walls of text increase scanning effort and hide key facts.",
                    )
                )

        sentences = _split_sentences(block.text)
        for sent in sentences:
            words = [w for w in _WORD_RE.findall(sent) if w != "CODEREF"]
            if len(words) < 3:
                continue

            metrics.sentence_count += 1
            all_words.extend(words)
            sent_lengths.append(len(words))

            # 1. Long sentence check
            if len(words) > config.max_sentence_words:
                sev = (
                    Severity.ERROR
                    if len(words) > config.max_sentence_words + 15
                    else Severity.WARNING
                )
                findings.append(
                    Finding(
                        rule_id="DS101",
                        dimension=Dimension.READABILITY,
                        severity=sev,
                        file_path=file_path,
                        line=block.line,
                        message=(
                            f"Long sentence ({len(words)} words; "
                            f"target <= {config.max_sentence_words})."
                        ),
                        excerpt=_truncate(sent),
                        suggestion="Break into two shorter sentences, one idea per sentence.",
                        why="Long sentences stretch syntactic dependencies and tax working memory.",
                    )
                )

            # 2–6. Core arXiv:2610.29162 psycholinguistic features
            depth = _estimate_clause_depth(sent)
            if depth > metrics.max_clause_depth:
                metrics.max_clause_depth = depth

            if nlp is not None:
                spacy_doc = nlp(sent)
                span, norm_span, compounds, rel_hits, denom_hits, inan_hits = (
                    _extract_spacy_features(spacy_doc, min_compound_len=config.max_noun_stack + 1)
                )
            else:
                span, norm_span = _estimate_dependency_metrics(sent, words)
                compounds = _find_stacked_noun_compounds_heuristic(
                    sent, min_len=config.max_noun_stack + 1
                )
                rel_hits = [
                    m.group(0)
                    for m in _REDUCED_RELATIVE_RE.finditer(sent)
                    if m.group(1).lower() not in FUNCTION_WORDS
                    and m.group(2).lower() not in FUNCTION_WORDS
                ]
                denom_hits = [
                    (m.group(1) or m.group(2))
                    for m in _DENOMINAL_VERB_RE.finditer(sent)
                    if (m.group(1) or m.group(2))
                ]
                inan_hits = [m.group(0) for m in _INANIMATE_AGENT_RE.finditer(sent)]

            dep_spans.append(span)
            norm_dep_spans.append(norm_span)

            if depth > config.max_clause_depth + 1 and len(words) >= 22:
                findings.append(
                    Finding(
                        rule_id="DS102",
                        dimension=Dimension.READABILITY,
                        severity=Severity.WARNING,
                        file_path=file_path,
                        line=block.line,
                        message=f"Deeply nested sentence (clause depth {depth}, norm MDD {norm_span:.2f}).",
                        excerpt=_truncate(sent),
                        suggestion="Flatten nested clauses into sequential sentences or bullet points.",
                        why="Center-embedded clauses force readers to hold unfinished ideas in working memory.",
                    )
                )

            for comp in compounds:
                metrics.stacked_noun_compounds += 1
                findings.append(
                    Finding(
                        rule_id="DS103",
                        dimension=Dimension.READABILITY,
                        severity=Severity.WARNING,
                        file_path=file_path,
                        line=block.line,
                        message=f"Stacked noun compound: '{comp}'.",
                        excerpt=_truncate(sent),
                        suggestion=f"Unpack '{comp}' using a preposition or verb (e.g. 'pipeline that transforms ...').",
                        why="Stacked noun phrases pack too much meaning into compressed syntax (arXiv:2610.29162).",
                    )
                )

            for rel in rel_hits:
                metrics.reduced_relatives += 1
                findings.append(
                    Finding(
                        rule_id="DS104",
                        dimension=Dimension.READABILITY,
                        severity=Severity.INFO,
                        file_path=file_path,
                        line=block.line,
                        message=f"Reduced object-relative clause: '{rel}'.",
                        excerpt=_truncate(sent),
                        suggestion="Add an explicit 'that' or 'which' to clarify the relationship.",
                        why="Omitting relative pronouns on object relatives increases re-parsing effort (arXiv:2610.29162).",
                    )
                )

            for denom in denom_hits:
                metrics.denominal_verbs += 1
                findings.append(
                    Finding(
                        rule_id="DS109",
                        dimension=Dimension.READABILITY,
                        severity=Severity.INFO,
                        file_path=file_path,
                        line=block.line,
                        message=f"Denominal verb: '{denom}'.",
                        excerpt=_truncate(sent),
                        suggestion=f"Replace '{denom}' with a plain, explicit action verb (e.g. 'shows', 'removes', 'uses').",
                        why="Verbing nouns packs hidden semantic complexity into a single predicate (arXiv:2610.29162).",
                    )
                )

            for inan in inan_hits:
                metrics.inanimate_agent_verbs += 1
                findings.append(
                    Finding(
                        rule_id="DS105",
                        dimension=Dimension.READABILITY,
                        severity=Severity.WARNING,
                        file_path=file_path,
                        line=block.line,
                        message=f"Inanimate subject with animate verb: '{inan}'.",
                        excerpt=_truncate(sent),
                        suggestion="Describe the concrete behaviour directly without personifying the component.",
                        why="Argument-structure animacy mismatches increase comprehension effort (arXiv:2610.29162).",
                    )
                )

            # Vague/abstract phrasing (Efficiency clarity hint, not an AI detector)
            for pattern, suggestion, why in _VAGUE_ABSTRACT_PATTERNS:
                for m in pattern.finditer(sent):
                    metrics.vague_abstract_phrases += 1
                    findings.append(
                        Finding(
                            rule_id="DS106",
                            dimension=Dimension.EFFICIENCY,
                            severity=Severity.INFO,
                            file_path=file_path,
                            line=block.line,
                            message=f"Vague or abstract phrasing: '{m.group(0)}'.",
                            excerpt=_truncate(sent),
                            suggestion=suggestion,
                            why=why,
                        )
                    )

            # Parenthetical overload
            parens = _PARENTHETICAL_RE.findall(sent)
            if len(parens) > config.max_parentheticals_per_sentence:
                metrics.parenthetical_overloads += 1
                findings.append(
                    Finding(
                        rule_id="DS108",
                        dimension=Dimension.READABILITY,
                        severity=Severity.INFO,
                        file_path=file_path,
                        line=block.line,
                        message=f"Multiple parenthetical asides ({len(parens)}) in one sentence.",
                        excerpt=_truncate(sent),
                        suggestion="Move secondary details into a follow-up sentence or footnote.",
                        why="Repeated parentheticals interrupt reading flow and raise cognitive load.",
                    )
                )

            metrics.passive_voice_count += len(_PASSIVE_RE.findall(sent))

            # Unusual word combinations (bigram unusualness, arXiv:2610.29162 feature #1)
            content_low = [
                w.lower()
                for w in words
                if len(w) > 3 and not w[0].isupper() and w.lower() not in config.allow_vocabulary
            ]
            for a, b in zip(content_low, content_low[1:], strict=False):
                total_bigrams += 1
                if (a, b) in COMMON_TECH_BIGRAMS:
                    continue
                if zipf_fn is not None:
                    if zipf_fn(a, "en") < 3.2 and zipf_fn(b, "en") < 3.2:
                        unusual_bigrams += 1
                else:
                    if a not in COMMON_TECH_VOCAB and b not in COMMON_TECH_VOCAB:
                        unusual_bigrams += 1

    metrics.word_count = len(all_words)
    if sent_lengths:
        sorted_lens = sorted(sent_lengths)
        metrics.avg_sentence_words = sum(sent_lengths) / len(sent_lengths)
        p90_idx = min(len(sorted_lens) - 1, int(0.9 * (len(sorted_lens) - 1)))
        metrics.p90_sentence_words = float(sorted_lens[p90_idx])
        metrics.max_sentence_words = max(sent_lengths)
    if dep_spans:
        metrics.avg_dependency_span = sum(dep_spans) / len(dep_spans)
        metrics.normalized_dependency_distance = sum(norm_dep_spans) / len(norm_dep_spans)
    if total_bigrams > 0:
        metrics.unusual_ngram_ratio = unusual_bigrams / total_bigrams
    metrics.flesch_reading_ease = _flesch_reading_ease(all_words, metrics.sentence_count)

    return metrics, findings
