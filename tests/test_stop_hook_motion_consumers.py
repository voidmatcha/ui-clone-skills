"""Completion consumes terminal motion verdicts and original generation times."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from ui_clone.fast import motion_receipts as mr
from ui_clone.fast import repair_plan


def _result(tmp_path: Path, name: str, text: str) -> Path:
    ref = tmp_path / 'tmp' / 'ref' / 'demo'
    path = ref / 'transitions' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return ref


@pytest.mark.parametrize('text', ['', '# hover-state-compare\n', '# header\n## .a [single]\n',
                                     '✅ a clean [single]\n'])
def test_hover_requires_closing_verdict(tmp_path: Path, text: str) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt', text)
    coverage = mr.motion_coverage(ref)
    assert coverage['families']['hover']['status'] == 'incomplete'
    assert coverage['unresolved']
    assert mr.final_completion({'pass': True}, ref)['tier'] == 'INCOMPLETE'


def test_hover_fallback_failure_and_sample_disclosure(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt', '✅ a clean [single]\n❌ fallback probe FAILED: wrong state\n')
    assert mr.motion_coverage(ref)['families']['hover']['status'] == 'fail'
    (ref / 'transitions/hover-state-result.txt').write_text(
        '# cap: MAX_HOVER_TARGETS=5 kept 5 of 51 speculative candidate(s)\n✅ a clean [single]\n'
        '✅ all 2 measured hover target-run(s) within SSIM threshold; fallback probe covered the rest\n')
    coverage = mr.motion_coverage(ref)
    assert coverage['families']['hover']['sampled'] == {'kept': 5, 'total': 51}
    assert 'hover pass, sampled 5 of 51' in coverage['text']


@pytest.mark.parametrize('row', ['| 10.06% | 25000 | 19290 | ❌ |', '| 25% | ERROR | - | ⚠️ |',
                                 '| 40% | 999 | 0 | ❌ |', '❌ 1/2 sample point(s) exceeded ceiling'])
def test_trajectory_failed_or_unmeasured_rows_are_unresolved(tmp_path: Path, row: str) -> None:
    ref = _result(tmp_path, 'video-motion-result.txt',
                  '## Scroll-driven motion\n✅ Scroll-driven motion clean\n# video-motion-compare: COMPLETE\n')
    (ref / 'transitions/trajectory-result.txt').write_text(row + '\n')
    assert mr.motion_coverage(ref)['families']['scroll']['status'] == 'fail'
    assert mr.final_completion({'pass': True}, ref)['tier'] == 'INCOMPLETE'
    issues = repair_plan._failed_trajectory(ref / 'transitions/trajectory-result.txt', ref_url='https://r.test',
                                            impl_url='http://i.test', session='s', ref_dir=ref)
    assert issues and issues[0]['rerunCommand']


def test_generated_stamp_survives_touch_and_seconds_precision(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt', '# generated: 2026-01-01T00:00:00Z\n✅ no hover targets\n')
    (ref / 'transition-spec.json').write_text(json.dumps({'transitions': [{'trigger': 'hover'}]}))
    stamp = mr._epoch('2026-01-01T00:00:00Z')
    assert stamp is not None
    os.utime(ref / 'transitions/hover-state-result.txt', (stamp + 100, stamp + 100))
    assert mr.motion_coverage(ref, not_before=stamp + 2)['families']['hover']['status'] == 'stale'
    assert mr.motion_coverage(ref, not_before=stamp + .4)['families']['hover']['status'] == 'pass'


def test_nonapplicable_stale_hover_does_not_block(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt', '# generated: 2026-01-01T00:00:00Z\n✅ no hover targets\n')
    os.utime(ref / 'transitions/hover-state-result.txt', (1, 1))
    stamp = mr._epoch('2026-01-01T00:00:00Z')
    assert stamp is not None
    coverage = mr.motion_coverage(ref, not_before=stamp + 1)
    assert 'hover' not in coverage['families']
    assert coverage['unresolved'] == []
    assert coverage['evaluated'] == []
    assert 'hover pass' not in coverage['text']


def test_incomplete_hover_routes_a_rerun(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt', '# hover-state-compare\n')
    (ref / 'fast-qa.json').write_text(json.dumps({'pass': True}))
    plan = repair_plan.build_repair_plan(ref_url='https://r.test', impl_url='http://i.test', component='demo',
                                        session='s', ref_root=ref.parent)
    assert any('hover-state-compare.sh' in issue.get('rerunCommand', '') for issue in plan['issues'])


# Verdict rows copied from the archived claude-serial benchmark evidence.
@pytest.mark.parametrize("name,text,status", [('zainab-kabira-portfolio-2026/ref', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 51 speculative candidate(s); NOT measured by this gate: #nav.nav-on-dark .nav-link | .ft-social a | .menu-link | body:has(.ft-head-btn | .nav-burger | .h-line | .h-letter | .play-circle | .logo-marquee-inner | .project-tile | .nav-back | body.night .nav-link | #nav.nav-on-light .nav-link | .menu-close | .cd-close | .cd-send | .cd-alt-mail | .cd-alt-social a | .ft-head-btn | .ai-photos-reset | body.night .ai-photos-reset | .aexp-head | .ff-card.ff-hikes | .ff-hikes | .ff-card.ff-wk | .ff-wk | .ff-gully | .ff-card.ff-gully | .ff-card.ff-quote | .ff-quote | .ff-blog | .ff-card.ff-blog | .ff-play-btn | .ff-card.ff-starry | .ff-starry | .pg-tile | .pgf-card.is-active | .pgf-arrow | .pgf-lb-close | .pgf-lb-nav | .cs-pager | .cs-pg-t | .rn-title-link | .rn-asset | html.cs-static .rn-asset | #existence-view .cs-cta-btn\n✅ .nav-avatar clean [single]\n✅ .nav-wave clean [single]\n✅ .nav-link clean [single]\n✅ .nav-cta pass-after-retry [single] — capture-flake-confirmed; inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial10/zainab-kabira-portfolio-2026/tmp/ref/zainab/transitions/hover-state/_nav-cta and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial10/zainab-kabira-portfolio-2026/tmp/ref/zainab/transitions/hover-state/_nav-cta-retry-1\n✅ .day-toggle clean [single]\n✅ all 5 measured hover target-run(s) within SSIM threshold; fallback probe covered the rest\n', 'pass'), ('redouane-oumahi/ref', '# cap: MAX_HOVER_TARGETS=0 kept 0 of 34 speculative candidate(s); NOT measured by this gate: .page-index .footer-link | .page-index .footer-instagram | .page-index .footer-tokonoma | .page-index .top-logo | .page-index .node | .page-index .expand-close | #awwwards | .page-index .node.gathered | .page-index .expand-full | #awwwards.awwwards-retracted | .page-index .expand-buy-btn | .page-index .expand-enquire-btn | .page-index .expand-enquire-btn.expand-enquire-btn--primary | .page-index .expand-enquire-btn.expand-enquire-btn--reserved | .page-index .category-pill | .page-about .top-logo | .page-about .icon-btn | .page-about .back-to-top-pill | .page-about .gallery-thumb | .page-about .about-pill | .page-about .footer-link | .page-about .footer-instagram | .page-about .footer-tokonoma | .page-cutout .top-logo | .page-cutout .icon-btn | .page-cutout .back-to-top-pill | .page-cutout .footer-link | .page-cutout .footer-instagram | .page-cutout .footer-tokonoma | .page-contact .top-logo | .page-contact .icon-btn | .page-contact .footer-link | .page-contact .footer-instagram | .page-contact .footer-tokonoma\n⚠️ cover-hover unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial8/redouane-oumahi/tmp/ref/oumahi/transitions/hover-state/cover-hover and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial8/redouane-oumahi/tmp/ref/oumahi/transitions/hover-state/cover-hover-retry-1\n⚠️ 1/1 hover target-run(s) unmeasurable\n', 'unmeasurable'), ('mad-dogs-design-concept/ref', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 16 speculative candidate(s); NOT measured by this gate: .SoundButton__toggle[data-v-7ebf37c0] | .CookieConsent-btn.ghost[data-v-0547aaad] | .CookieConsent-btn.accent[data-v-0547aaad] | .icon.hoverBlack[data-v-8ff36f43] | .button.secondary[data-v-c944897c]:not([disabled]):not(.disabled) | .button.accentSecondary[data-v-c944897c]:not([disabled]):not(.disabled) | .button.icon[data-v-c944897c]:not([disabled]):not(.disabled) | .HeaderSocials a[data-v-4587ce1c] | .UpstairsButton[data-v-b92e75ea] | .UpstairsButton--iconOnly[data-v-b92e75ea] | .is-footer .SoundButton__toggle[data-v-7ebf37c0]\n❌ a:not(.current-route) divergence [single] — inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial9/mad-dogs-design-concept/tmp/ref/mad-dogs/transitions/hover-state/a_not__current-route_/diff-frames/; no capture retry allowed\n⚠️ .button.primary[data-v-c944897c]:not([disabled]):not(.disabled) unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial9/mad-dogs-design-concept/tmp/ref/mad-dogs/transitions/hover-state/_button_primary_data-v-c944897c__not__disabled___not__disabled_ and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial9/mad-dogs-design-concept/tmp/ref/mad-dogs/transitions/hover-state/_button_primary_data-v-c944897c__not__disabled___not__disabled_-retry-1\n❌ .Socials a[data-v-653b9b22] divergence [single] — inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial9/mad-dogs-design-concept/tmp/ref/mad-dogs/transitions/hover-state/_Socials_a_data-v-653b9b22_/diff-frames/; no capture retry allowed\n❌ 2/3 hover target-run(s) diverged\n', 'fail'), ('tiagofragoso/ref', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 10 speculative candidate(s); NOT measured by this gate: .link-btn | .reel-fallback-retry | body.arranging .wall-x | .lightbox-close | .modal-close\n⚠️ .nav-link unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_nav-link and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_nav-link-retry-1\n⚠️ .video-box unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_video-box and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_video-box-retry-1\n⚠️ .work-grid a.vg-box unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_work-grid_a_vg-box and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_work-grid_a_vg-box-retry-1\n⚠️ .work-grid a.pg-box unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_work-grid_a_pg-box and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial/tiagofragoso/tmp/ref/tiagofragoso/transitions/hover-state/_work-grid_a_pg-box-retry-1\n⚠️ 4/4 hover target-run(s) unmeasurable\n', 'unmeasurable'), ('risk/ref', 'INCOMPLETE: no selected hover target was measured and fallback verified none; capped or absent candidates remain unproven\nINCOMPLETE: declared hover coverage is unresolved\n', 'fail'), ('hirotos/ref', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 11 speculative candidate(s); NOT measured by this gate: .projects-language-toggle button | .projects-marquee__item | .projects-gridzoom__grid | .projects-gridzoom__item | .projects-zoom__link | :is(.projects-zoom__map li:has(button\n✅ .site-nav a pass-after-retry [single] — capture-flake-confirmed; inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial2/hirotos/tmp/ref/hirotos/transitions/hover-state/_site-nav_a and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial2/hirotos/tmp/ref/hirotos/transitions/hover-state/_site-nav_a-retry-1\n✅ all 1 measured hover target-run(s) within SSIM threshold; fallback probe covered the rest\n', 'pass'), ('penguin-music/retained', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 47 speculative candidate(s); NOT measured by this gate: .pui-searchbar | .pui-searchbar .pui-round | .pui-gear | #phase1-host .tweakpane-host::-webkit-scrollbar-thumb | #open-tests-btn | #tests-drawer .close-drawer | .controls button | .source-btn | .yt-tab | .yt-result | #camera-timeline .ct-btn | #camera-timeline .ct-pose .ct-x | #camera-timeline .ct-cue | #camera-timeline .ct-cue.look | .primary-btn | .stop-btn | .player-controls button | .pui-toast-link | .pui-stations-arrow | .pui-station.is-on | .pui-src-stop | .pui-pill | .pui-pill-primary | .pui-x | .pui-g2shot .pui-g2m-share | .sc-attrib | .pui-reanalyze | .pui-min .pui-dock-chip | .pui-radio-bar | .pui-radio-btn | .pui-radio-vol | .pui-share-note-btn | .pui-x-plain | #public-ui .pui-x-plain | .pui-swatch | .pui-s2-send | .pui-s2 .pui-swatch | .pui-s2 .pui-swatch.is-on | .pui-s2-credit a | .pui-settings-send | .pui-settings-credit a | .pui-chip-src.is-on\n✅ .view-controls clean [single]\n❌ station divergence [single] — inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial3/penguin-music/tmp/ref/penguin/transitions/hover-state/station/diff-frames/; no capture retry allowed\n❌ d divergence [single] — inspect /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial3/penguin-music/tmp/ref/penguin/transitions/hover-state/d/diff-frames/; no capture retry allowed\n❌ 2/3 hover target-run(s) diverged\n', 'fail'), ('penguin-music/ref', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 47 speculative candidate(s); NOT measured by this gate: .pui-searchbar | .pui-searchbar .pui-round | .pui-gear | #phase1-host .tweakpane-host::-webkit-scrollbar-thumb | #open-tests-btn | #tests-drawer .close-drawer | .controls button | .source-btn | .yt-tab | .yt-result | #camera-timeline .ct-btn | #camera-timeline .ct-pose .ct-x | #camera-timeline .ct-cue | #camera-timeline .ct-cue.look | .primary-btn | .stop-btn | .player-controls button | .pui-toast-link | .pui-stations-arrow | .pui-station.is-on | .pui-src-stop | .pui-pill | .pui-pill-primary | .pui-x | .pui-g2shot .pui-g2m-share | .sc-attrib | .pui-reanalyze | .pui-min .pui-dock-chip | .pui-radio-bar | .pui-radio-btn | .pui-radio-vol | .pui-share-note-btn | .pui-x-plain | #public-ui .pui-x-plain | .pui-swatch | .pui-s2-send | .pui-s2 .pui-swatch | .pui-s2 .pui-swatch.is-on | .pui-s2-credit a | .pui-settings-send | .pui-settings-credit a | .pui-chip-src.is-on\n❌ .view-controls divergence-after-retry [single] — attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial3/penguin-music/tmp/ref/penguin/transitions/hover-state/_view-controls and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial3/penguin-music/tmp/ref/penguin/transitions/hover-state/_view-controls-retry-1\n❌ pui-chip-src divergence-after-retry [single] — attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial3/penguin-music/tmp/ref/penguin/transitions/hover-state/pui-chip-src and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial3/penguin-music/tmp/ref/penguin/transitions/hover-state/pui-chip-src-retry-1\n❌ 2/2 hover target-run(s) diverged\n', 'fail'), ('pragadheesh/ref', '# cap: MAX_HOVER_TARGETS=5 kept 5 of 18 speculative candidate(s); NOT measured by this gate: .project-row | .about-photo-wrap | .footer-links-email | .footer-barrel-link | .featured-item | .awards-cert | .awards-link | .expertise-card:nth-child(2) | .expertise-card:nth-child(3) | .expertise-card:nth-child(4) | .expertise-card:nth-child(5) | .project-row--ai | .awards-lightbox-close\n✅ featured-item-1 clean [single]\n✅ featured-item-2 clean [single]\n✅ project-row-1 clean [single]\n✅ .expertise-card:nth-child(1) clean [single]\n✅ footer-barrel-email clean [single]\n✅ nav-work clean [single]\n⚠️ .nav-link unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/hover-state/_nav-link and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/hover-state/_nav-link-retry-1\n⚠️ .nav-icon unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/hover-state/_nav-icon and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/hover-state/_nav-icon-retry-1\n✅ .hero clean [single]\n✅ .expertise-list:has(.expertise-card clean [single]\n⚠️ .expertise-card unmeasurable-after-retry [single] — status 2; attempts: /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/hover-state/_expertise-card and /tmp/ucs-bench-pilot/awwwards-20261010/claude-serial4/pragadheesh/tmp/ref/pragadheesh/transitions/hover-state/_expertise-card-retry-1\n⚠️ 3/11 hover target-run(s) unmeasurable\n', 'unmeasurable')])
def test_archived_hover_verdict_rows(tmp_path: Path, name: str, text: str, status: str) -> None:
    ref = _result(tmp_path, "hover-state-result.txt", text)
    assert mr.motion_coverage(ref)["families"]["hover"]["status"] == status, name


def test_completion_cli_rejects_summary_only_pass(tmp_path: Path) -> None:
    from ui_clone.fast import completion
    ref = tmp_path / 'ref'
    ref.mkdir()
    (ref / 'fast-qa.json').write_text(json.dumps({'pass': True}))
    assert completion.main(["ref", "--ref-root", str(tmp_path)]) == 1
    stored = json.loads((ref / 'fast-qa.json').read_text())
    assert stored['completion']['tier'] == 'INCOMPLETE'
    assert stored['acceptance']['accepted'] is False


def test_click_incomplete_discovery_overrides_setup_unmeasurable(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'click-state-result.txt',
                  '⚠️ UNMEASURABLE: requested click targets were not resolved\n'
                  '❌ 0/0 click target-run(s) diverged, 0/0 UNMEASURABLE; discovery incomplete=1\n')
    assert mr.motion_coverage(ref)['families']['click']['status'] == 'fail'


def test_trajectory_clean_table_keeps_scroll_pass(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'video-motion-result.txt',
                  '## Scroll-driven motion\n✅ Scroll-driven motion clean\n# video-motion-compare: COMPLETE\n')
    (ref / 'transitions/trajectory-result.txt').write_text('| 10.06% | 0 | 0 | ✅ |\n')
    assert mr.motion_coverage(ref)['families']['scroll']['status'] == 'pass'


def test_unmeasurable_hover_is_never_superseded_by_clean_row(tmp_path: Path) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt',
                  '⚠️ .a unmeasurable [single]\n✅ .a clean [single]\n'
                  '✅ all 1 measured hover target-run(s) within SSIM threshold\n')
    assert mr.motion_coverage(ref)['families']['hover']['status'] == 'unmeasurable'


def test_archived_pragadheesh_run5_hover_footer(tmp_path: Path) -> None:
    # The retained run5 file ends with the same completed unmeasurable verdict.
    ref = _result(tmp_path, 'hover-state-result.txt',
                  '⚠️ .nav-link unmeasurable-after-retry [single] — status 2\n'
                  '# coverage: measured=11 failed=0 unmeasurable=3 fallbackFailed=0\n'
                  '⚠️ 3/11 hover target-run(s) unmeasurable\n')
    assert mr.motion_coverage(ref)['families']['hover']['status'] == 'unmeasurable'


def test_final_completion_uses_environment_and_marker_before_report_root(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref = _result(tmp_path, 'hover-state-result.txt', '# generated: 2026-01-01T00:00:00Z\n✅ no hover targets\n')
    (ref / 'transition-spec.json').write_text(json.dumps({'transitions': [{'trigger': 'hover'}]}))
    root = tmp_path / 'impl-current'
    root.mkdir()
    src = root / 'index.html'
    src.write_text('current source')
    old_root = tmp_path / 'impl-old'
    old_root.mkdir()
    old_source = old_root / 'index.html'
    old_source.write_text('old source')
    os.utime(old_source, (1, 1))
    report = {'pass': True, 'implementationInputs': {'root': str(old_root)}}
    monkeypatch.setenv('UI_CLONE_IMPL_ROOT', str(root))
    assert mr.final_completion(report, ref)['tier'] == 'INCOMPLETE'
    monkeypatch.delenv('UI_CLONE_IMPL_ROOT')
    (ref / '.default-done-impl-root').write_text('impl-current')
    assert mr.final_completion(report, ref)['tier'] == 'INCOMPLETE'
    (ref / '.default-done-impl-root').unlink()
    assert mr.final_completion(report, ref)['tier'] == 'PASS'
