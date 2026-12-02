#!/usr/bin/env python3
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
import unittest


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_lt_similarity import extract_verso_uses, paired_blocks, score_pair  # noqa: E402
from check_lt_source_pairs import Block  # noqa: E402
from _source_metadata import source_lean_label_aliases, source_lean_targets  # noqa: E402


def verso_block(body: str, header: str = ':::theorem "demo"') -> Block:
    lines = [header, *body.splitlines(), ":::"]
    return Block("verso", 1, len(lines), header, lines)


def tex_block(body: str) -> Block:
    lines = ['```tex "demo"', *body.splitlines(), '```']
    return Block("tex", 1, len(lines), 'tex "demo"', lines)


def write_config(root: Path, default_chapters: list[str]) -> None:
    config = "\n".join(
        [
            'package_name = "DemoBlueprint"',
            'blueprint_main = "BlueprintMain"',
            'formalization_path = "Demo"',
            'chapter_root = "."',
            'tex_source_glob = "./blueprint/src/chapter/*.tex"',
            '',
            '[lt]',
            f'default_chapters = [{", ".join(repr(path) for path in default_chapters)}]',
            '',
        ]
    )
    (root / 'verso-harness.toml').write_text(config, encoding='utf-8')


class CheckLtSimilarityTests(unittest.TestCase):
    def test_source_lean_targets_collects_current_metadata(self) -> None:
        source = "\\lean{Demo.one, Demo.two}\n% \\lean{Demo.commented}\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chapter = root / "blueprint" / "src" / "chapter"
            chapter.mkdir(parents=True)
            (chapter / "Demo.tex").write_text(source, encoding="utf-8")
            targets = source_lean_targets(root, "blueprint/src/chapter/*.tex")

        self.assertEqual(targets, {"Demo.one", "Demo.two"})

    def test_source_multi_labels_and_declarations_map_positionally(self) -> None:
        source = r"""
\begin{lemma}
  \label{Demo.first_label,
    Demo.second_label}
  \lean{Demo.firstDeclaration,
    Demo.secondDeclaration}
  Alpha.
\end{lemma}
""".strip()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chapter = root / "blueprint" / "src" / "chapter"
            chapter.mkdir(parents=True)
            (chapter / "Demo.tex").write_text(source, encoding="utf-8")

            aliases = source_lean_label_aliases(
                root, "blueprint/src/chapter/*.tex"
            )

        self.assertEqual(aliases["Demo.firstDeclaration"], {"Demo.first_label"})
        self.assertEqual(aliases["Demo.secondDeclaration"], {"Demo.second_label"})

    def test_explicit_source_label_alias_preserves_witness_and_local_dependency(self) -> None:
        source = r"\begin{definition}\label{def: value}\lean{Demo.value}Value.\end{definition}"
        verso = verso_block("Alpha.", ':::theorem "demo" (uses := "def:value")')
        tex = tex_block(r"\begin{theorem}\label{demo}\uses{def: value}Alpha.\end{theorem}")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Example.tex").write_text(source, encoding="utf-8")
            default_aliases = source_lean_label_aliases(root, "*.tex")
            aliases = source_lean_label_aliases(
                root, "*.tex", (("def: value", "def:value"),)
            )
            with self.assertRaisesRegex(SystemExit, "absent from the TeX source"):
                source_lean_label_aliases(root, "*.tex", (("missing", "def:value"),))

        self.assertEqual(default_aliases["Demo.value"], {"def: value"})
        self.assertEqual(aliases["Demo.value"], {"def:value"})
        self.assertEqual(aliases["def: value"], {"def:value"})
        self.assertEqual(score_pair(verso, tex, source_aliases=default_aliases).exact_drift_count, 2)
        self.assertEqual(score_pair(verso, tex, source_aliases=aliases).exact_drift_count, 0)
        self.assertIn(r"\uses{def: value}", tex.lines[1])

    def test_source_one_label_with_multiple_declarations_maps_all_to_label(
        self,
    ) -> None:
        source = r"""
\begin{lemma}
  \label{Demo.shared_label}
  \lean{Demo.firstDeclaration, Demo.secondDeclaration}
  Alpha.
\end{lemma}
""".strip()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chapter = root / "blueprint" / "src" / "chapter"
            chapter.mkdir(parents=True)
            (chapter / "Demo.tex").write_text(source, encoding="utf-8")

            aliases = source_lean_label_aliases(
                root, "blueprint/src/chapter/*.tex"
            )

        self.assertEqual(aliases["Demo.firstDeclaration"], {"Demo.shared_label"})
        self.assertEqual(aliases["Demo.secondDeclaration"], {"Demo.shared_label"})

    def test_source_proof_declarations_do_not_become_statement_label_aliases(self) -> None:
        source = r"""
\begin{theorem}
  \label{main-result}
  \lean{Demo.main}
  Alpha.
\end{theorem}
\begin{proof}
  \lean{Demo.helper}
  Alpha.
\end{proof}
""".strip()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chapter = root / "blueprint" / "src" / "chapter"
            chapter.mkdir(parents=True)
            (chapter / "Demo.tex").write_text(source, encoding="utf-8")

            aliases = source_lean_label_aliases(root, "blueprint/src/chapter/*.tex")

        self.assertEqual(aliases, {"Demo.main": {"main-result"}})

    def test_metadata_and_markup_are_ignored(self) -> None:
        verso = verso_block(
            'Alpha {uses "foo"}[] {bpref "bar"}[] [Beta](https://example.com) and $`Gamma`$.'
        )
        tex = tex_block(
            r"""
\label{foo}
\uses{bar}
Alpha Beta and Gamma.
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertGreaterEqual(score.token_ratio, 0.99)

    def test_multiple_uses_and_comma_separated_metadata_are_extracted(self) -> None:
        verso = verso_block(
            'Alpha {uses "foo"}[] and {uses "bar"}[].',
            header=':::theorem "demo" (lean := "Baz.qux, Demo.quux")',
        )
        tex = tex_block(
            r"""
\lean{Baz.qux, Demo.quux}
\uses{foo, bar}
Alpha.
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.verso_uses, {"foo", "bar"})
        self.assertEqual(score.tex_uses, {"foo", "bar"})
        self.assertEqual(score.verso_lean, {"Baz.qux", "Demo.quux"})
        self.assertEqual(score.tex_lean, {"Baz.qux", "Demo.quux"})
        self.assertEqual(score.metadata_diff_count, 0)

    def test_source_lean_target_alias_authorizes_current_declaration(self) -> None:
        verso = verso_block(
            "Alpha.",
            header=':::theorem "demo" (lean := "Demo.currentName")',
        )
        tex = tex_block("\\lean{Demo.oldName}\nAlpha.")
        score = score_pair(
            verso,
            tex,
            lean_target_aliases={"Demo.oldName": "Demo.currentName"},
        )
        self.assertEqual(score.tex_lean, {"Demo.currentName"})
        self.assertEqual(score.missing_lean, set())
        self.assertEqual(score.extra_lean, set())

    def test_proof_lean_attachment_is_source_matched_but_not_a_node_label(self) -> None:
        verso = verso_block(
            "By the supporting equalities, the result follows.",
            header=':::proof "main-result/proof" (lean := "Demo.helper")',
        )
        tex = tex_block(
            r"""\begin{proof}
\lean{Demo.helper}
By the supporting equalities, the result follows.
\end{proof}"""
        )

        score = score_pair(verso, tex)

        self.assertEqual(score.verso_lean, {"Demo.helper"})
        self.assertEqual(score.tex_lean, {"Demo.helper"})
        self.assertEqual(score.metadata_diff_count, 0)
        self.assertEqual(score.label_regrounding_candidates, set())

    def test_proof_lean_attachment_cannot_satisfy_statement_lean_metadata(self) -> None:
        statement = verso_block(
            "Alpha.", header=':::theorem "main-result" (lean := "Demo.helper")'
        )
        statement_tex = tex_block(
            r"""\begin{theorem}
\label{main-result}
\lean{Demo.main}
Alpha.
\end{theorem}"""
        )

        score = score_pair(statement, statement_tex)

        self.assertEqual(score.missing_lean, {"Demo.main"})
        self.assertEqual(score.extra_lean, {"Demo.helper"})

    def test_unresolved_source_lean_target_is_recorded_without_requiring_link(self) -> None:
        verso = verso_block("Alpha.", header=':::theorem "demo"')
        tex = tex_block("\\lean{Demo.notImplemented}\nAlpha.")
        score = score_pair(
            verso,
            tex,
            unresolved_lean_targets={"Demo.notImplemented"},
        )
        self.assertEqual(score.tex_lean, set())
        self.assertEqual(score.unresolved_tex_lean, {"Demo.notImplemented"})
        self.assertEqual(score.missing_lean, set())
        self.assertEqual(score.extra_lean, set())

    def test_proof_source_lean_requires_matching_proof_attachments(self) -> None:
        proof = verso_block(
            "We prove it.",
            header=":::proof",
        )
        tex = tex_block(
            "\\begin{proof}\\lean{Demo.firstProof, Demo.secondProof}\n"
            "We prove it.\n\\end{proof}"
        )
        score = score_pair(proof, tex)
        self.assertEqual(score.unsupported_proof_lean, {"Demo.firstProof", "Demo.secondProof"})
        self.assertEqual(score.tex_lean, {"Demo.firstProof", "Demo.secondProof"})
        self.assertEqual(score.missing_lean, {"Demo.firstProof", "Demo.secondProof"})
        self.assertEqual(score.unresolved_tex_lean, set())
        self.assertEqual(score.pure_metadata_diff_count, 2)

        partially_attached_proof = verso_block(
            "We prove it.",
            header=':::proof "demo-proof" (lean := "Demo.firstProof")',
        )
        partial_score = score_pair(partially_attached_proof, tex)
        self.assertEqual(partial_score.unsupported_proof_lean, {"Demo.secondProof"})
        self.assertEqual(partial_score.missing_lean, {"Demo.secondProof"})
        self.assertEqual(partial_score.extra_lean, set())

        attached_proof = verso_block(
            "We prove it.",
            header=':::proof "demo-proof" (lean := "Demo.firstProof, Demo.secondProof")',
        )
        attached_score = score_pair(attached_proof, tex)
        self.assertEqual(attached_score.unsupported_proof_lean, set())
        self.assertEqual(attached_score.missing_lean, set())
        self.assertEqual(attached_score.extra_lean, set())
        self.assertEqual(attached_score.pure_metadata_diff_count, 0)

    def test_source_lean_use_resolves_to_selected_blueprint_label(self) -> None:
        verso = verso_block(
            "Alpha.",
            header=':::theorem "demo" (uses := "target_label")',
        )
        tex = tex_block("\\uses{Demo.target}\nAlpha.")
        score = score_pair(
            verso,
            tex,
            source_aliases={"Demo.target": {"target_label"}},
        )
        self.assertEqual(score.tex_uses, {"target_label"})
        self.assertEqual(score.metadata_diff_count, 0)

    def test_source_lean_ref_resolves_to_selected_blueprint_label(self) -> None:
        verso = verso_block('See {bpref "target_label"}[].')
        tex = tex_block("See theorem~\\ref{Demo.target}.")
        score = score_pair(
            verso,
            tex,
            source_aliases={"Demo.target": {"target_label"}},
        )
        self.assertEqual(score.tex_refs, {"target_label"})
        self.assertEqual(score.extra_bprefs, set())

    def test_source_lean_use_does_not_legalize_declaration_as_node_id(self) -> None:
        verso = verso_block(
            "Alpha.",
            header=':::theorem "demo" (uses := "Demo.target")',
        )
        tex = tex_block("\\uses{Demo.target}\nAlpha.")
        score = score_pair(
            verso,
            tex,
            source_aliases={"Demo.target": {"target_label"}},
        )
        self.assertEqual(score.missing_uses, {"target_label"})
        self.assertEqual(score.extra_uses, {"Demo.target"})

    def test_block_uses_string_option_is_extracted(self) -> None:
        self.assertEqual(
            extract_verso_uses(':::theorem "demo" (uses := "foo, bar")\nAlpha.'),
            {"foo", "bar"},
        )

    def test_dependency_list_uses_extracts_positive_string_labels(self) -> None:
        self.assertEqual(
            extract_verso_uses(
                ':::theorem "demo" (uses := ["foo", -"bar", Demo.formalDep])\nAlpha.'
            ),
            {"foo"},
        )

    def test_inline_role_payloads_are_visible_text_and_metadata_is_extracted(self) -> None:
        verso = verso_block(
            'Alpha {uses "foo" (intent := "auxiliary")}[Foo] and {bpref "bar"}[Bar].'
        )
        tex = tex_block(
            r"""
\uses{foo}
Alpha Foo and Bar~\ref{bar}.
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.verso_uses, {"foo"})
        self.assertEqual(score.verso_bprefs, {"bar"})
        self.assertEqual(score.extra_uses, set())
        self.assertEqual(score.extra_bprefs, set())
        self.assertGreaterEqual(score.token_ratio, 0.99)

    def test_automatic_inline_uses_with_payload_are_ignored_as_manual_metadata(self) -> None:
        verso = verso_block(
            'Alpha {uses "auto" (origin := "automatic")}[generated dependency].'
        )
        tex = tex_block("Alpha generated dependency.")
        score = score_pair(verso, tex)
        self.assertEqual(score.verso_uses, set())
        self.assertEqual(score.extra_uses, set())
        self.assertGreaterEqual(score.token_ratio, 0.99)

    def test_standalone_uses_lines_are_ignored_in_similarity(self) -> None:
        cases = [
            'Uses {uses "foo"}[].',
            'Uses {uses "foo"}[] and {uses "bar"}[].',
            'Uses {uses "foo"}[], {uses "bar"}[], and {uses "baz"}[].',
        ]
        tex = tex_block(
            r"""
\uses{foo, bar, baz}
Alpha.
""".strip()
        )
        for body in cases:
            with self.subTest(body=body):
                verso = verso_block(f"Alpha.\n{body}")
                score = score_pair(verso, tex)
                self.assertGreaterEqual(score.token_ratio, 0.99)

    def test_refs_are_reported_as_hints_not_uses(self) -> None:
        verso = verso_block("Alpha.")
        tex = tex_block(
            r"""
\uses{foo}
By theorem~\ref{bar} and theorem~\ref{baz}.
Alpha.
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.tex_uses, {"foo"})
        self.assertEqual(score.tex_refs, {"bar", "baz"})
        self.assertEqual(score.strong_ref_candidates, set())
        self.assertEqual(score.soft_ref_hints, {"bar", "baz"})

    def test_cleveref_refs_are_reported_as_hints(self) -> None:
        verso = verso_block("Alpha.")
        tex = tex_block(
            r"""
Alpha \Cref{bar,baz} \cref{quux}.
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.tex_refs, {"bar", "baz", "quux"})
        self.assertEqual(score.soft_ref_hints, {"bar", "baz", "quux"})
        self.assertGreaterEqual(score.token_ratio, 0.99)

    def test_section_refs_are_not_reported_as_blueprint_node_hints(self) -> None:
        verso = verso_block("Alpha.", header="")
        tex = tex_block(
            r"""
Alpha \cref{sec:overview}.
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.tex_refs, {"sec:overview"})
        self.assertEqual(score.soft_ref_hints, set())
        self.assertEqual(score.ref_hint_count, 0)

    def test_bprefs_discharge_source_ref_hints_without_uses_edge(self) -> None:
        verso = verso_block('By theorem {bpref "bar"}[]. Alpha.')
        tex = tex_block(
            r"""
\begin{proof}
By theorem~\ref{bar}.
Alpha.
\end{proof}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.tex_refs, {"bar"})
        self.assertEqual(score.verso_bprefs, {"bar"})
        self.assertEqual(score.extra_uses, set())
        self.assertEqual(score.extra_bprefs, set())
        self.assertEqual(score.ref_hint_count, 0)
        self.assertGreaterEqual(score.token_ratio, 0.99)

    def test_local_only_bprefs_are_metadata_drift(self) -> None:
        verso = verso_block('Alpha {bpref "bar"}[].')
        tex = tex_block(
            r"""
\begin{proof}
Alpha.
\end{proof}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.verso_bprefs, {"bar"})
        self.assertEqual(score.extra_bprefs, {"bar"})
        self.assertEqual(score.pure_metadata_diff_count, 1)

    def test_env_refs_with_uses_are_strong_candidates(self) -> None:
        verso = verso_block('Alpha {uses "foo"}[].')
        tex = tex_block(
            r"""
\begin{proof}
\uses{foo}
By theorem~\ref{bar}.
\end{proof}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.tex_env_kind, "proof")
        self.assertEqual(score.strong_ref_candidates, {"bar"})
        self.assertGreaterEqual(score.metadata_diff_count, 2)

    def test_env_refs_without_uses_are_medium_hints(self) -> None:
        verso = verso_block("Alpha.")
        tex = tex_block(
            r"""
\begin{proof}
By theorem~\ref{bar}.
\end{proof}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.tex_env_kind, "proof")
        self.assertEqual(score.env_ref_hints, {"bar"})
        self.assertEqual(score.strong_ref_candidates, set())

    def test_label_regrounding_candidates_detect_wrapper_node(self) -> None:
        verso = verso_block("Alpha.", header=':::theorem "english_wrapper" (lean := "Demo.foo")')
        tex = tex_block(
            r"""
\begin{theorem}
\label{Demo.foo}
\lean{Demo.foo}
Alpha.
\end{theorem}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.label_regrounding_candidates, {"Demo.foo"})

    def test_outer_repo_placeholder_lean_is_flagged(self) -> None:
        verso = verso_block("Alpha.", header=':::theorem "demo" (lean := "Demo.foo_placeholder")')
        tex = tex_block(
            r"""
\begin{theorem}
\label{demo}
Alpha.
\end{theorem}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.placeholder_lean_attachments, {"Demo.foo_placeholder"})

    def test_source_placeholder_lean_is_not_flagged_as_outer_repo_placeholder(self) -> None:
        verso = verso_block("Alpha.", header=':::theorem "demo" (lean := "Demo.foo_placeholder")')
        tex = tex_block(
            r"""
\begin{theorem}
\label{demo}
\lean{Demo.foo_placeholder}
Alpha.
\end{theorem}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertEqual(score.placeholder_lean_attachments, set())

    def test_witness_mismatch_detects_multi_env_proof_witness(self) -> None:
        verso = verso_block("Alpha.", header=':::proof "Demo.foo"')
        tex = tex_block(
            r"""
\begin{lemma}
\label{Demo.foo}
Alpha.
\end{lemma}
\begin{proof}
Alpha.
\end{proof}
""".strip()
        )
        score = score_pair(verso, tex)
        self.assertIn("multi_env_witness", score.witness_mismatch_hints)
        self.assertNotIn("proof_without_proof_env", score.witness_mismatch_hints)

    def test_unrelated_pair_scores_low(self) -> None:
        verso = verso_block("alpha beta gamma")
        tex = tex_block("delta epsilon zeta")
        score = score_pair(verso, tex)
        self.assertLessEqual(score.token_ratio, 0.1)

    def test_local_witness_scores_better_than_oversized_witness(self) -> None:
        verso = verso_block("Restricted products commute with finite products.")
        local_tex = tex_block(
            r"""
\begin{corollary}
Restricted products commute with finite products.
\end{corollary}
""".strip()
        )
        oversized_tex = tex_block(
            r"""
\subsection{Products}
\begin{lemma}
Restricted products commute with finite products.
\end{lemma}
\begin{remark}
This may fail without openness because filtered colimits and products need not commute.
\end{remark}
\begin{proof}
We need continuity in both directions and several finite-stage reductions.
\end{proof}
\begin{corollary}
Matrices over restricted products are also homeomorphic.
\end{corollary}
""".strip()
        )

        local_score = score_pair(verso, local_tex)
        oversized_score = score_pair(verso, oversized_tex)
        self.assertGreater(local_score.token_ratio, oversized_score.token_ratio)

    def test_adjacent_pairing_matches_informal_blocks(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::theorem "demo"
Alpha beta gamma.
:::
```tex "demo/theorem"
\\begin{theorem}
Alpha beta gamma.
\\end{theorem}
```

Plain prose block.
```tex "demo/prose"
Plain prose block.
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            pairs, errors = paired_blocks(path)
            self.assertEqual(errors, [])
            self.assertEqual(len(pairs), 2)

    def test_cli_fail_below_catches_bad_pair(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::theorem "demo"
Alpha beta gamma.
:::
```tex "demo/theorem"
\\begin{theorem}
Delta epsilon zeta.
\\end{theorem}
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--fail-below",
                    "0.50",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)

    def test_cli_default_is_summary_first(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::theorem "demo" (lean := "Demo.foo")
Alpha {uses "foo"}[].
:::
```tex "demo/theorem"
\\begin{theorem}
\\lean{Demo.bar}
\\uses{bar}
Alpha.
\\end{theorem}
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--top",
                    "3",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertIn("- metadata-focus:", result.stdout)
            self.assertNotIn("missing_uses=['bar']", result.stdout)
            self.assertIn("pure_metadata=", result.stdout)

    def test_cli_separates_ref_review_from_exact_drift(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::proof "demo"
Alpha.
:::
```tex "demo/proof"
\\begin{proof}
By theorem~\\ref{bar}.
\\end{proof}
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--top",
                    "3",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertIn("drift=0", result.stdout)
            self.assertIn("ref_review=1", result.stdout)
            self.assertIn("- ref-review:", result.stdout)
            self.assertNotIn("- metadata-focus:", result.stdout)

    def test_cli_bprefs_clear_ref_review(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::proof "demo"
By theorem {bpref "bar"}[].
:::
```tex "demo/proof"
\\begin{proof}
By theorem~\\ref{bar}.
\\end{proof}
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--top",
                    "3",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertIn("drift=0", result.stdout)
            self.assertIn("ref_review=0", result.stdout)
            self.assertNotIn("- ref-review:", result.stdout)
            self.assertNotIn("- metadata-focus:", result.stdout)

    def test_cli_refs_clear_ref_review_and_ref_payload_drift(self) -> None:
        content = """#doc (Manual) "Demo" =>

Intro {ref "bar"}[the theorem with a long rendered title].
```tex
Intro \\Cref{bar}.
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--top",
                    "3",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertIn("low=0", result.stdout)
            self.assertIn("ref_review=0", result.stdout)
            self.assertNotIn("- ref-review:", result.stdout)

    def test_cli_surfaces_placeholder_lean_priority(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::theorem "demo" (lean := "Demo.foo_placeholder")
Alpha.
:::
```tex "demo/theorem"
\\begin{theorem}
\\label{demo}
Alpha.
\\end{theorem}
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--top",
                    "3",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertIn("placeholder_lean=1", result.stdout)
            self.assertIn("- LT-priority-1:", result.stdout)

    def test_cli_verbose_shows_detailed_metadata(self) -> None:
        content = """#doc (Manual) "Demo" =>

:::theorem "demo" (lean := "Demo.foo")
Alpha {uses "foo"}[].
:::
```tex "demo/theorem"
\\begin{theorem}
\\lean{Demo.bar}
\\uses{bar}
Alpha.
\\end{theorem}
```
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, ["Demo.lean"])
            path = root / "Demo.lean"
            path.write_text(content, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "check_lt_similarity.py"),
                    "--project-root",
                    tmp,
                    str(path),
                    "--top",
                    "3",
                    "--verbose",
                ],
                cwd=SCRIPT_DIR.parent,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertIn("missing_uses=['bar']", result.stdout)
            self.assertIn("label_reground=", result.stdout)


if __name__ == "__main__":
    unittest.main()
