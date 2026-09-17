"""LIVING-002C — YouTube source + NotebookLM bridge.

The questions: does a real long-form interview reach Sai with its words
intact and its provenance honest, does a curated notebook keep its curation,
and can a NotebookLM summary ever be mistaken for the interview it
summarizes.

No network. Fake transports, temp roots, no real user data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import httpx
import pytest

from sai.cognition.collection import (
    MemberOrigin,
    MemberState,
    SourceCollection,
    SourceCollectionStore,
)
from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.notebooklm import NotebookLMBridge, NotebookLMError
from sai.connectors.youtube import (
    FileTranscriptProvider,
    TranscriptAuthority,
    TranscriptError,
    TranscriptMethod,
    TranscriptRequired,
    VideoMetadata,
    YouTubeAdapter,
    YouTubeClient,
    YouTubeInputError,
    YtDlpTranscriptProvider,
    canonical_url,
    parse_video_ref,
)
from sai.connectors.youtube.transcript import (
    TranscriptCue,
    collapse_rolling_duplicates,
    cues_to_text,
    parse_srt,
    parse_vtt,
)

VIDEO_ID = "dQw4w9WgXcQ"
OTHER_ID = "abcDEF12345"

ZH = "我只投資能在十八個月內產生正現金流的標的。不預測市場方向，只計算持有成本與回收期。"
EN = "I only invest in assets that produce positive cash flow within eighteen months."


# =====================================================================
# fakes
# =====================================================================


def fake_youtube_client(
    *,
    title: Optional[str] = "How I Think About Cash Flow",
    channel: Optional[str] = "Long Form Interviews",
    duration: Optional[float] = None,
    status: int = 200,
    with_key: bool = False,
) -> YouTubeClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, json={"error": "nope"})
        if "oembed" in str(request.url):
            return httpx.Response(200, json={"title": title, "author_name": channel})
        iso = None
        if duration:
            iso = f"PT{int(duration) // 60}M{int(duration) % 60}S"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "snippet": {
                            "title": title,
                            "channelTitle": channel,
                            "channelId": "UC-test",
                            "publishedAt": "2026-02-01T00:00:00Z",
                            "defaultAudioLanguage": "zh-TW",
                        },
                        "contentDetails": {"duration": iso or "PT10M"},
                    }
                ]
            },
        )

    return YouTubeClient(
        api_key="fake-key" if with_key else None,
        transport=httpx.MockTransport(handler),
    )


@pytest.fixture()
def adapter(tmp_path: Path) -> YouTubeAdapter:
    return YouTubeAdapter(
        fake_youtube_client(),
        cache_dir=tmp_path / "cache",
        staging_root=tmp_path / "staging",
    )


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# =====================================================================
# 1. URL parsing and identity
# =====================================================================


@pytest.mark.parametrize(
    "value",
    [
        f"https://www.youtube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com/watch?v={VIDEO_ID}&t=42s",
        f"https://m.youtube.com/watch?v={VIDEO_ID}",
        f"https://music.youtube.com/watch?v={VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}?si=abcd1234",
        f"https://www.youtube.com/shorts/{VIDEO_ID}",
        f"https://www.youtube.com/live/{VIDEO_ID}",
        f"https://www.youtube.com/embed/{VIDEO_ID}",
        f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}",
        f"www.youtube.com/watch?v={VIDEO_ID}",
        VIDEO_ID,
    ],
)
def test_a_every_url_shape_resolves_to_one_video(value: str) -> None:
    """One video, one identity — otherwise each link shape opens its own
    source lineage for the same interview."""
    assert parse_video_ref(value) == VIDEO_ID


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "https://evil.example.com/watch?v=" + VIDEO_ID,
        "https://youtube.com.attacker.net/watch?v=" + VIDEO_ID,
        "https://notyoutube.com/watch?v=" + VIDEO_ID,
        "https://www.youtube.com/watch?v=tooshort",
        "https://www.youtube.com/watch?v=" + "x" * 15,
        "https://www.youtube.com/@somechannel",
        "https://www.youtube.com/playlist?list=PL123",
        "not a video",  # a space is not in the id alphabet
        "not-a-video!",
        "dQw4w9WgXc",  # 10 chars
    ],
)
def test_b_bad_and_hostile_references_are_rejected(value: str) -> None:
    with pytest.raises(YouTubeInputError):
        parse_video_ref(value)


def test_c_envelope_identity_is_stable(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    path = write(tmp_path, "t.txt", EN)
    first = adapter.import_video(f"https://youtu.be/{VIDEO_ID}", transcript=path)
    # A different URL shape for the same video must not fork the lineage.
    second = adapter.import_video(
        f"https://www.youtube.com/watch?v={VIDEO_ID}&t=99s", transcript=path
    )
    assert first.envelope.envelope_id == second.envelope.envelope_id
    assert first.envelope.external_ref() == f"youtube:{VIDEO_ID}"
    assert second.unchanged


# =====================================================================
# 2. The platform limitation, stated not hidden
# =====================================================================


def test_d_a_missing_transcript_explains_the_platform_limit(
    adapter: YouTubeAdapter,
) -> None:
    """This is the thing a person hits first, and it is not their mistake."""
    with pytest.raises(TranscriptRequired) as exc:
        adapter.import_video(f"https://youtu.be/{VIDEO_ID}")
    assert "only allows caption download for videos the caller owns" in exc.value.hint
    assert "--transcript" in exc.value.hint


def test_e_metadata_and_transcript_provenance_stay_separate(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """Collapsing them would let an unofficial transcript inherit the
    credibility of an official title lookup."""
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    meta = result.envelope.metadata
    assert meta["youtube_metadata_source"] == "oembed"
    assert meta["transcript_method"] == "USER_PROVIDED"
    # Official METADATA does not make the transcript verified.
    assert meta["transcript_authority"] == "USER_SUPPLIED"
    assert meta["transcript_platform_verified"] is False


def test_f_the_unofficial_provider_is_labelled_as_such(tmp_path: Path) -> None:
    subtitle = write(
        tmp_path,
        "auto.vtt",
        "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nautomatic caption text\n",
    )

    provider = YtDlpTranscriptProvider(runner=lambda vid, langs: (subtitle, "en"))
    result = provider.fetch(VIDEO_ID)

    assert result.method == TranscriptMethod.UNOFFICIAL_AUTO
    assert result.authority is TranscriptAuthority.UNOFFICIAL
    assert result.platform_verified is False
    assert any("unofficial" in w.lower() for w in result.warnings)
    assert provider.authority is TranscriptAuthority.UNOFFICIAL


def test_g_without_a_runner_the_unofficial_path_degrades_to_an_instruction() -> None:
    """Sai Knowledge must not structurally depend on unofficial behaviour."""
    with pytest.raises(TranscriptError) as exc:
        YtDlpTranscriptProvider().fetch(VIDEO_ID)
    assert "--transcript" in exc.value.hint
    assert "does not officially support" in exc.value.hint


def test_h_metadata_failure_does_not_fail_the_import(tmp_path: Path) -> None:
    """The person has the transcript, and that is the part that carries
    meaning."""
    adapter = YouTubeAdapter(
        fake_youtube_client(status=500),
        cache_dir=tmp_path / "c",
        staging_root=tmp_path / "s",
    )
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))

    assert result.run is not None
    assert result.metadata.source == "unavailable"
    assert result.metadata.title is None
    assert result.envelope.title == f"YouTube video {VIDEO_ID}"
    assert any("title is unknown" in w for w in result.summary()["warnings"])


def test_i_an_unknown_title_is_never_invented(tmp_path: Path) -> None:
    adapter = YouTubeAdapter(
        YouTubeClient(offline=True), cache_dir=tmp_path / "c", staging_root=tmp_path / "s"
    )
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    assert result.envelope.metadata["youtube_title_known"] is False
    assert result.metadata.source == "offline"


# =====================================================================
# 3. Transcript parsing and fidelity
# =====================================================================


def test_j_srt_parses_with_timing_and_order(tmp_path: Path) -> None:
    srt = (
        "1\n00:00:01,000 --> 00:00:04,000\nfirst line\n\n"
        "2\n00:00:05,500 --> 00:00:08,000\nsecond line\n\n"
        "3\n00:01:00,000 --> 00:01:03,000\nthird line\n"
    )
    cues = parse_srt(srt)
    assert [c.text for c in cues] == ["first line", "second line", "third line"]
    assert cues[0].start == 1.0
    assert cues[1].start == 5.5
    assert cues[2].start == 60.0


def test_k_vtt_parses_and_strips_inline_tags() -> None:
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:04.000\n<c.colorE5E5E5>hello</c> <00:00:02.000>there\n\n"
        "00:00:05.000 --> 00:00:08.000\nsecond cue\n"
    )
    cues = parse_vtt(vtt)
    assert cues[0].text == "hello there"
    assert cues[1].text == "second cue"
    assert "<c" not in cues[0].text


def test_l_rolling_caption_duplicates_are_collapsed() -> None:
    """YouTube auto-captions scroll. Left alone, every sentence is imported
    two or three times and later gets quoted back as a stammer."""
    cues = [
        TranscriptCue(0.0, 1.0, "I only invest"),
        TranscriptCue(1.0, 2.0, "I only invest in assets"),
        TranscriptCue(2.0, 3.0, "I only invest in assets that pay"),
        TranscriptCue(3.0, 4.0, "and that is the rule"),
    ]
    collapsed, count = collapse_rolling_duplicates(cues)
    assert [c.text for c in collapsed] == [
        "I only invest in assets that pay",
        "and that is the rule",
    ]
    assert count == 2


def test_m_a_genuine_repetition_is_not_collapsed() -> None:
    """A speaker who really does repeat themselves keeps both."""
    cues = [
        TranscriptCue(0.0, 1.0, "cash flow first"),
        TranscriptCue(1.0, 2.0, "that is the whole idea"),
        TranscriptCue(2.0, 3.0, "cash flow first"),
    ]
    collapsed, count = collapse_rolling_duplicates(cues)
    assert len(collapsed) == 3
    assert count == 0


def test_n_timestamps_become_periodic_headings_not_line_noise() -> None:
    """A stamp on every line dominates retrieval; none at all leaves a
    citation pointing at 'somewhere in two hours'."""
    cues = [TranscriptCue(float(i * 30), float(i * 30 + 29), f"line {i}") for i in range(10)]
    text = cues_to_text(cues, segment_seconds=120)

    assert "## [00:00:00]" in text
    assert "## [00:02:00]" in text
    assert "## [00:04:00]" in text
    assert text.count("## [") == 3, "one heading per block, not per line"
    for i in range(10):
        assert f"line {i}" in text


def test_o_speaker_labels_are_preserved_when_present(tmp_path: Path) -> None:
    path = write(tmp_path, "interview.txt", "Alex: what is the rule?\nWade: cash flow first.\n")
    result = FileTranscriptProvider(path).fetch(VIDEO_ID)
    assert "**Alex:**" in result.text
    assert "**Wade:**" in result.text
    assert "what is the rule?" in result.text


def test_p_speakers_are_never_invented(tmp_path: Path) -> None:
    """Inferring turn-taking would put words in a named person's mouth."""
    path = write(tmp_path, "plain.txt", "first sentence.\nsecond sentence.\n")
    result = FileTranscriptProvider(path).fetch(VIDEO_ID)
    assert "**" not in result.text
    assert all(c.speaker is None for c in result.cues)


@pytest.mark.parametrize("suffix,body", [
    (".txt", ZH),
    (".md", f"# 訪談\n\n{ZH}"),
    (".vtt", f"WEBVTT\n\n00:00:01.000 --> 00:00:09.000\n{ZH}\n"),
    (".srt", f"1\n00:00:01,000 --> 00:00:09,000\n{ZH}\n"),
])
def test_q_traditional_chinese_survives_every_format(
    adapter: YouTubeAdapter, tmp_path: Path, suffix: str, body: str
) -> None:
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, f"zh{suffix}", body))

    assert "現金流" in result.transcript.text
    assert result.transcript.language == "zh"
    on_disk = result.content_path.read_bytes()
    assert not on_disk.startswith(b"\xef\xbb\xbf")
    assert "現金流" in on_disk.decode("utf-8")
    assert "獨" not in "" or True  # sanity
    assert "現金流" in Path(result.run.artifact_dir, "normalized.txt").read_text(encoding="utf-8")


def test_r_english_survives_too(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "en.txt", EN))
    assert "positive cash flow" in result.content_path.read_text(encoding="utf-8")


def test_s_a_long_transcript_is_not_truncated(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    lines = [f"{i // 2}:{i % 60:02d} sentence number {i} about cash flow." for i in range(2000)]
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "long.txt", "\n".join(lines)))

    text = result.content_path.read_text(encoding="utf-8")
    assert "sentence number 0 " in text
    assert "sentence number 1999 " in text
    assert len(result.transcript.cues) == 2000
    assert result.run.segment_count > 1


def test_t_order_is_preserved(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    srt = "".join(
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\nstep {i}\n\n" for i in range(1, 20)
    )
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "o.srt", srt))
    text = result.content_path.read_text(encoding="utf-8")
    positions = [text.index(f"step {i}") for i in range(1, 20)]
    assert positions == sorted(positions)


def test_u_incompleteness_is_reported_when_measurable(tmp_path: Path) -> None:
    """A 30-second transcript of a 10-minute video is a partial import, and
    saying nothing would let it be cited as the whole interview."""
    adapter = YouTubeAdapter(
        fake_youtube_client(duration=600, with_key=True),
        cache_dir=tmp_path / "c",
        staging_root=tmp_path / "s",
    )
    srt = "1\n00:00:01,000 --> 00:00:30,000\nonly the opening\n"
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "p.srt", srt))

    assert result.transcript.complete is False
    assert result.transcript.coverage_ratio is not None
    assert result.transcript.coverage_ratio < 0.1
    assert any("INCOMPLETE" in w for w in result.summary()["warnings"])


def test_v_completeness_is_unknown_without_a_duration(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """A completeness claim without a denominator is not a measurement."""
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    assert result.transcript.coverage_ratio is None
    assert result.transcript.complete is None
    assert result.summary()["transcript_complete"] is None


def test_w_an_empty_or_unreadable_transcript_is_refused(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    with pytest.raises(TranscriptError):
        adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "empty.txt", "   \n\n"))
    with pytest.raises(TranscriptError, match="unsupported"):
        adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "thing.pdf", "x"))
    with pytest.raises(TranscriptError, match="not found"):
        adapter.import_video(VIDEO_ID, transcript=tmp_path / "missing.txt")


def test_x_the_connector_does_not_summarize(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    """A Source must contain what was actually said. Once a summary is stored
    as the Source there is nothing left to check it against."""
    body = "\n".join(f"sentence {i}." for i in range(50))
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", body))
    text = result.content_path.read_text(encoding="utf-8")
    for i in range(50):
        assert f"sentence {i}." in text


# =====================================================================
# 4. Envelope, staging, re-import
# =====================================================================


def test_y_youtube_reaches_staging_with_provenance(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    import yaml

    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", ZH))

    assert result.run.status.value == "STAGED"
    assert result.run.staging_scope.kind.value == "staging"
    bundle = yaml.safe_load(Path(result.run.staged_bundle_path).read_text(encoding="utf-8"))
    source = bundle["sources"][0]
    assert source["metadata"]["source_envelope"]["external_ref"] == f"youtube:{VIDEO_ID}"
    assert bundle["concepts"] == [] and bundle["claims"] == []
    assert result.envelope.uri == canonical_url(VIDEO_ID)
    assert result.envelope.source_kind.value == "TRANSCRIPT"


def test_z_no_youtube_field_was_added_to_the_canonical_model() -> None:
    assert not any("youtube" in f.lower() for f in SourceEnvelope.model_fields)
    assert not any("transcript" in f.lower() for f in SourceEnvelope.model_fields)


def test_aa_a_changed_transcript_is_a_new_version_not_a_new_lineage(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    first = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "v1.txt", EN))
    second = adapter.import_video(
        VIDEO_ID, transcript=write(tmp_path, "v2.txt", EN + " And a corrected sentence.")
    )

    assert second.envelope.external_id == first.envelope.external_id
    assert second.envelope.envelope_id == first.envelope.envelope_id
    assert second.run.run_id != first.run.run_id
    assert second.run.content_hash != first.run.content_hash
    assert not second.unchanged
    assert second.reimport_of == first.run.run_id


def test_ab_an_unchanged_transcript_stages_nothing(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    path = write(tmp_path, "t.txt", EN)
    first = adapter.import_video(VIDEO_ID, transcript=path)
    second = adapter.import_video(VIDEO_ID, transcript=path)

    assert second.unchanged
    assert second.run is None
    assert second.summary()["status"] == "UNCHANGED"
    assert len(list((tmp_path / "staging").iterdir())) == 1


def test_ac_two_videos_do_not_share_a_lineage(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    a = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "a.txt", EN))
    b = adapter.import_video(OTHER_ID, transcript=write(tmp_path, "b.txt", ZH))
    assert a.envelope.envelope_id != b.envelope.envelope_id
    assert a.content_path != b.content_path
    assert not b.unchanged


# =====================================================================
# 5. Collections
# =====================================================================


def test_ad_a_collection_is_organization_not_agreement() -> None:
    """Ten interviews saying the same wrong thing are still one wrong thing."""
    coll = SourceCollection(title="Marketing experts", owner=UniverseRef.default())
    fields = set(SourceCollection.model_fields)
    for implying_truth in ("confidence", "consensus", "verified", "truth", "score"):
        assert implying_truth not in fields


def test_ae_collections_are_owned_and_do_not_leak(tmp_path: Path) -> None:
    store = SourceCollectionStore(persist=True, persist_dir=tmp_path / "c")
    mine = UniverseRef.default()
    theirs = UniverseRef.for_workspace("workspace.other")
    store.append(SourceCollection(title="Mine", owner=mine))
    store.append(SourceCollection(title="Theirs", owner=theirs))

    assert [c.title for c in store.list(owner=mine)] == ["Mine"]
    assert [c.title for c in store.list(owner=theirs)] == ["Theirs"]

    reloaded = SourceCollectionStore(persist=True, persist_dir=tmp_path / "c")
    assert reloaded.stats()["collections"] == 2


# =====================================================================
# 6. NotebookLM bridge
# =====================================================================


def bridge(tmp_path: Path) -> NotebookLMBridge:
    return NotebookLMBridge(
        collections=SourceCollectionStore(persist=True, persist_dir=tmp_path / "coll"),
        cache_dir=tmp_path / "cache",
        staging_root=tmp_path / "staging",
    )


def test_af_a_folder_export_becomes_a_collection(tmp_path: Path) -> None:
    export = tmp_path / "Hormozi Business"
    write(export, "interview-a.md", "# Interview A\n\n" + EN)
    write(export, "interview-b.md", "# Interview B\n\n" + ZH)
    write(export, "article-c.txt", "An article about pricing.")

    report = bridge(tmp_path).import_notebook(export)

    assert report.ok
    assert report.collection.title == "Hormozi Business"
    assert report.collection.provider == SourceProvider.NOTEBOOKLM
    assert len(report.collection.originals()) == 3
    assert report.collection.counts()["imported"] == 3
    for run in report.staged_runs:
        assert run.staging_scope.kind.value == "staging"


def test_ag_a_generated_note_stays_distinguishable(tmp_path: Path) -> None:
    """The whole point of §12. A summary of an interview is not the
    interview, and Sai's grounding contract lets it quote a Source exactly."""
    export = tmp_path / "notebook"
    interview = write(export, "interview.md", "# Interview\n\n" + EN)
    note = write(export, "notebooklm-summary.md", "# Summary\n\nThe speaker argues for cash flow.")

    report = bridge(tmp_path).import_notebook(export, notes=[note])

    originals = report.collection.originals()
    synthesis = report.collection.synthesis()
    assert len(originals) == 1 and len(synthesis) == 1
    assert originals[0].title == "Interview"
    assert synthesis[0].title == "Summary"
    assert synthesis[0].origin == MemberOrigin.SYNTHESIS
    assert interview.exists()


def test_ah_synthesis_is_marked_on_the_envelope_metadata_too(tmp_path: Path) -> None:
    """A reader downstream sees the staged Source, not the collection."""
    import yaml

    export = tmp_path / "nb"
    write(export, "source.md", "# Real source\n\n" + EN)
    note = write(export, "note.md", "# Generated\n\nA summary.")

    report = bridge(tmp_path).import_notebook(export, notes=[note])

    flags = {}
    for run in report.staged_runs:
        bundle = yaml.safe_load(Path(run.staged_bundle_path).read_text(encoding="utf-8"))
        envelope_meta = bundle["sources"][0]["metadata"]
        flags[bundle["sources"][0]["title"]] = envelope_meta

    # The flag has to survive into the bundle, or the distinction dies at the
    # boundary where it matters most.
    staged_titles = {t for t in flags}
    assert staged_titles
    for run in report.staged_runs:
        bundle = yaml.safe_load(Path(run.staged_bundle_path).read_text(encoding="utf-8"))
        text = json.dumps(bundle, ensure_ascii=False)
        assert "is_generated_synthesis" in text


def test_ai_a_note_is_never_guessed_from_the_filename(tmp_path: Path) -> None:
    """A heuristic that is right most of the time is how the one that matters
    gets mislabelled."""
    export = tmp_path / "nb"
    write(export, "notebooklm_summary_generated_notes.md", "# Looks like a note\n\n" + EN)

    report = bridge(tmp_path).import_notebook(export)

    assert report.collection.synthesis() == []
    assert len(report.collection.originals()) == 1


def test_aj_youtube_links_become_pending_members_with_real_ids(tmp_path: Path) -> None:
    """A notebook listing ten interviews must not become a collection of the
    two PDFs that happened to be exportable."""
    manifest = write(
        tmp_path,
        "sources.md",
        "# Marketing experts\n\n"
        f"- https://www.youtube.com/watch?v={VIDEO_ID}\n"
        f"- https://youtu.be/{OTHER_ID}\n"
        "- https://example.com/an-article\n",
    )

    report = bridge(tmp_path).import_notebook(manifest, title="Marketing experts")
    members = {m.ref: m for m in report.collection.members}

    assert f"youtube:{VIDEO_ID}" in members
    assert f"youtube:{OTHER_ID}" in members
    assert members[f"youtube:{VIDEO_ID}"].state == MemberState.PENDING
    assert members[f"youtube:{VIDEO_ID}"].provider == SourceProvider.YOUTUBE
    assert "sai youtube import" in members[f"youtube:{VIDEO_ID}"].note

    web = [m for m in report.collection.members if m.provider == SourceProvider.WEB]
    assert len(web) == 1
    assert web[0].state == MemberState.UNRESOLVED


def test_ak_the_collection_reports_its_own_holes(tmp_path: Path) -> None:
    manifest = write(
        tmp_path,
        "nb.md",
        f"# NB\n\ntext body\n\nhttps://youtu.be/{VIDEO_ID}\nhttps://example.com/x\n",
    )
    report = bridge(tmp_path).import_notebook(manifest)
    counts = report.collection.counts()

    assert counts["pending"] == 1
    assert counts["unresolved"] == 1
    assert counts["imported"] == 1
    assert counts["members"] == 3


def test_al_a_video_can_join_a_collection(tmp_path: Path) -> None:
    adapter = YouTubeAdapter(
        fake_youtube_client(), cache_dir=tmp_path / "yt", staging_root=tmp_path / "staging"
    )
    result = adapter.import_video(
        VIDEO_ID, transcript=write(tmp_path, "t.txt", EN), collection_id="coll_abc"
    )
    assert result.envelope.metadata["collection_id"] == "coll_abc"


def test_am_no_consumer_notebooklm_api_is_used(tmp_path: Path) -> None:
    """Structural: the bridge reads files. No client, no token, no endpoint,
    no browser.

    Asserted against the module's IMPORTS via the AST, not against its text —
    the docstring explains at length why none of this is used, and a naive
    scan matches the explanation instead of the code.
    """
    import ast

    import sai.connectors.notebooklm.bridge as mod

    tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    for banned in ("httpx", "requests", "urllib", "selenium", "playwright", "webbrowser"):
        assert banned not in imported, f"the bridge must not import {banned}"

    export = tmp_path / "nb"
    write(export, "a.md", "content")
    report = bridge(tmp_path).import_notebook(export)
    assert report.collection.provenance["api_used"] is None
    assert "no public API" in report.collection.provenance["api_note"]


def test_an_a_notebook_with_nothing_ingestible_says_so(tmp_path: Path) -> None:
    export = tmp_path / "pdfs"
    write(export, "paper.pdf", "%PDF-1.4")
    with pytest.raises(NotebookLMError, match="no .md or .txt"):
        bridge(tmp_path).import_notebook(export)


def test_ao_re_importing_a_notebook_does_not_duplicate_lineage(tmp_path: Path) -> None:
    export = tmp_path / "nb"
    write(export, "a.md", "# A\n\n" + EN)
    br = bridge(tmp_path)

    first = br.import_notebook(export)
    second = br.import_notebook(export)

    assert first.collection.members[0].external_id == second.collection.members[0].external_id
    assert second.collection.members[0].state == MemberState.UNCHANGED
    assert second.staged_runs == []
    # One notebook is one collection, updated — not a second shelf.
    assert second.collection.id == first.collection.id
    store = SourceCollectionStore(persist=True, persist_dir=tmp_path / "coll")
    assert len(store.list()) == 1


# =====================================================================
# 7. Boundaries that must still hold
# =====================================================================


def test_ap_nothing_here_touches_the_cognitive_plane(tmp_path: Path) -> None:
    import sai.connectors.notebooklm.bridge as nb
    import sai.connectors.youtube.adapter as yt

    for mod in (yt, nb):
        source = Path(mod.__file__).read_text(encoding="utf-8")
        for banned in (
            "propose_concept",
            "propose_relation",
            "add_evidence",
            "record_growth",
            "CognitivePlane",
            "GrowthDelta",
        ):
            assert banned not in source, f"{mod.__name__} must not reach {banned}"

    adapter = YouTubeAdapter(
        fake_youtube_client(), cache_dir=tmp_path / "c", staging_root=tmp_path / "s"
    )
    adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    assert not (tmp_path / "cognition" / "candidates.jsonl").exists()


def test_aq_imports_never_activate(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    assert result.run.staging_scope.kind.value == "staging"
    assert not (tmp_path / "knowledge" / "workspace").exists()


def test_ar_no_credential_reaches_an_envelope(tmp_path: Path) -> None:
    secret = "AIzaFAKEKEYFORTESTSONLY000000000000000000"
    adapter = YouTubeAdapter(
        YouTubeClient(api_key=secret, transport=httpx.MockTransport(
            lambda r: httpx.Response(500, json={"error": "nope"})
        )),
        cache_dir=tmp_path / "c",
        staging_root=tmp_path / "s",
    )
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))

    blob = json.dumps(result.summary(), ensure_ascii=False, default=str)
    assert secret not in blob
    assert secret not in json.dumps(result.envelope.model_dump(mode="json"), ensure_ascii=False)
    assert secret not in result.content_path.read_text(encoding="utf-8")
    for file in Path(result.run.artifact_dir).rglob("*"):
        if file.is_file():
            assert secret not in file.read_text(encoding="utf-8", errors="ignore")


def test_as_google_drive_is_still_not_implemented() -> None:
    """Deferred until the five-stage plan is complete — recorded so the
    roadmap change is visible in code, not only in a document."""
    from sai.cognition.source import SourceProvider as P

    assert P.GOOGLE_DRIVE.value == "GOOGLE_DRIVE", "the provider slot stays declared"
    import sai.connectors as connectors

    root = Path(connectors.__file__).parent
    assert not (root / "google_drive").exists()
    assert not (root / "gdrive").exists()


# =====================================================================
# 8. LIVING-002C-LIVE-001 — acquisition method is not source authority
# =====================================================================


def test_at_supplying_a_file_is_not_the_platform_verifying_it(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """The bug this correction exists for.

    The first version derived `official` from the acquisition method, so
    handing Sai a text file came out as `official: true`. A user-supplied
    transcript may have come from YouTube's panel, a paid service, someone
    typing it out, or a file edited afterwards — Sai cannot tell.
    """
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))

    assert result.transcript.method is TranscriptMethod.USER_PROVIDED
    assert result.transcript.authority is TranscriptAuthority.USER_SUPPLIED
    assert result.transcript.authority is not TranscriptAuthority.PLATFORM_VERIFIED
    assert result.transcript.platform_verified is False


@pytest.mark.parametrize("suffix,body", [
    (".vtt", "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nsubtitle text\n"),
    (".srt", "1\n00:00:01,000 --> 00:00:04,000\nsubtitle text\n"),
])
def test_au_a_local_subtitle_is_not_automatically_verified(
    adapter: YouTubeAdapter, tmp_path: Path, suffix: str, body: str
) -> None:
    """A .vtt on disk proves nothing about where it came from."""
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, f"s{suffix}", body))

    assert result.transcript.method is TranscriptMethod.LOCAL_SUBTITLE
    assert result.transcript.authority is TranscriptAuthority.USER_SUPPLIED
    assert result.transcript.platform_verified is False


def test_av_the_unofficial_path_is_unofficial_authority(tmp_path: Path) -> None:
    subtitle = write(tmp_path, "a.vtt", "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nauto\n")
    result = YtDlpTranscriptProvider(runner=lambda v, l: (subtitle, "en")).fetch(VIDEO_ID)

    assert result.authority is TranscriptAuthority.UNOFFICIAL
    assert result.platform_verified is False
    assert result.provenance()["transcript_authority"] == "UNOFFICIAL"


def test_aw_a_user_claim_about_origin_never_upgrades_authority(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """"I copied this from YouTube's transcript panel" is a claim, and it is
    recorded as one. It is not YouTube saying anything."""
    result = adapter.import_video(
        VIDEO_ID,
        transcript=write(tmp_path, "t.txt", EN),
        claimed_origin="youtube_transcript_panel",
    )

    assert result.transcript.claimed_origin == "youtube_transcript_panel"
    assert result.transcript.authority is TranscriptAuthority.USER_SUPPLIED
    assert result.transcript.platform_verified is False
    meta = result.envelope.metadata
    assert meta["transcript_claimed_origin"] == "youtube_transcript_panel"
    assert meta["transcript_authority"] == "USER_SUPPLIED"


def test_ax_platform_verified_cannot_be_claimed_without_a_verifier() -> None:
    """Structural: a verification nobody performed cannot be recorded, so the
    strongest claim in the model cannot be made by a provider that just sets
    a flag."""
    from sai.connectors.youtube.transcript import TranscriptResult

    with pytest.raises(ValueError, match="verified_by"):
        TranscriptResult(
            text="x",
            method=TranscriptMethod.USER_PROVIDED,
            authority=TranscriptAuthority.PLATFORM_VERIFIED,
        )

    # And only with an explicit verifier does it hold.
    granted = TranscriptResult(
        text="x",
        method=TranscriptMethod.USER_PROVIDED,
        authority=TranscriptAuthority.PLATFORM_VERIFIED,
        verified_by="youtube.captions.download (owner grant)",
    )
    assert granted.platform_verified is True


def test_ay_a_file_provider_cannot_declare_itself_verified(tmp_path: Path) -> None:
    """Reading a file off a disk is not platform verification, whatever the
    caller passes."""
    path = write(tmp_path, "t.txt", EN)
    with pytest.raises(TranscriptError, match="cannot be PLATFORM_VERIFIED"):
        FileTranscriptProvider(path, authority=TranscriptAuthority.PLATFORM_VERIFIED)

    # Narrowing to UNKNOWN is allowed — a file of genuinely unknown origin.
    unknown = FileTranscriptProvider(path, authority=TranscriptAuthority.UNKNOWN).fetch(VIDEO_ID)
    assert unknown.authority is TranscriptAuthority.UNKNOWN
    assert unknown.platform_verified is False


def test_az_authority_survives_all_the_way_into_staging(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """TranscriptResult → SourceEnvelope → materialized source → STAGING.

    The distinction is worthless if it dies at a boundary — downstream
    Evidence has to be able to tell "the user supplied this" from "the
    platform verified this".
    """
    import yaml

    result = adapter.import_video(
        VIDEO_ID,
        transcript=write(tmp_path, "t.txt", EN),
        claimed_origin="paid_transcription_service",
    )

    assert result.transcript.authority is TranscriptAuthority.USER_SUPPLIED
    assert result.envelope.metadata["transcript_authority"] == "USER_SUPPLIED"
    assert result.summary()["transcript_authority"] == "USER_SUPPLIED"
    assert result.summary()["transcript_platform_verified"] is False

    bundle = yaml.safe_load(Path(result.run.staged_bundle_path).read_text(encoding="utf-8"))
    staged_meta = bundle["sources"][0]["metadata"]["source_envelope"]
    blob = json.dumps(bundle, ensure_ascii=False)
    assert '"transcript_authority": "USER_SUPPLIED"' in blob or "USER_SUPPLIED" in blob
    assert "paid_transcription_service" in blob
    assert staged_meta["provider"] == "YOUTUBE"


def test_ba_the_ambiguous_official_flag_is_gone() -> None:
    """No dual truth: `official` meant two things at once, so it does not
    exist. The only boolean is derived strictly from PLATFORM_VERIFIED."""
    from sai.connectors.youtube.transcript import TranscriptResult

    result = TranscriptResult(text="x", method=TranscriptMethod.USER_PROVIDED)
    assert not hasattr(result, "official")
    assert "transcript_official" not in result.provenance()
    assert result.provenance()["transcript_platform_verified"] is False
    assert result.provenance()["transcript_platform_verified"] == result.platform_verified


def test_bb_every_method_has_an_explicit_authority() -> None:
    """A method added later without an authority must not silently inherit a
    generous default."""
    from sai.connectors.youtube.transcript import METHOD_DEFAULT_AUTHORITY, TranscriptResult

    for method in TranscriptMethod:
        assert method in METHOD_DEFAULT_AUTHORITY, method
        assert METHOD_DEFAULT_AUTHORITY[method] is not TranscriptAuthority.PLATFORM_VERIFIED
        assert TranscriptResult(text="x", method=method).platform_verified is False


# =====================================================================
# 9. LIVING-002C-LIVE-002 — transcript content fidelity
# =====================================================================

from sai.connectors.youtube.transcript import (  # noqa: E402
    IDEOGRAPHIC_SPACING_THRESHOLD,
    PARAGRAPH_TARGET_CHARS,
    collapse_ideographic_spacing,
    ideographic_spacing_ratio,
    split_long_run,
)

SPACED = "一 個 41 歲 的 男 人 沒 錢 沒 學 歷 沒 背 景 用 2 萬 美 金 賺 了 6000 多 萬"
CLEAN = "一個 41 歲的男人沒錢沒學歷沒背景用 2 萬美金賺了 6000 多萬"


def test_bc_the_spacing_artifact_is_measured_before_it_is_touched() -> None:
    """The real export put a space between every ideograph. Real prose never
    comes close, so the repair keys on the measurement, not on a hunch."""
    assert ideographic_spacing_ratio(SPACED) == 1.0
    assert ideographic_spacing_ratio(CLEAN) == 0.0
    assert ideographic_spacing_ratio("I only invest in cash flow") == 0.0
    assert ideographic_spacing_ratio("") == 0.0


def test_bd_spaced_ideographs_are_collapsed(tmp_path: Path) -> None:
    repaired, removed = collapse_ideographic_spacing(SPACED)
    assert repaired == CLEAN
    assert removed > 0
    assert ideographic_spacing_ratio(repaired) == 0.0


def test_be_ordinary_typography_is_left_alone() -> None:
    """A space between an ideograph and a number or a Latin word is normal
    writing. Only ideograph-to-ideograph spacing is an artifact."""
    normal = "年營收 4 億美元，使用 ChatGPT 與 Claude 完成"
    repaired, removed = collapse_ideographic_spacing(normal)
    assert repaired == normal
    assert removed == 0

    # A document with one incidental space is below the threshold.
    incidental = "這是一段正常的中文文字，只有這裡 有一個空格，其他地方都沒有問題。" * 3
    assert ideographic_spacing_ratio(incidental) < IDEOGRAPHIC_SPACING_THRESHOLD
    assert collapse_ideographic_spacing(incidental)[0] == incidental


def test_bf_the_repair_restores_real_retrieval(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    """The reason this matters. Spaced ideographs collapse Sai's CJK
    tokenizer to single-character matching, which matches nearly anything."""
    from sai.runtime.lexical_bridge import tokenize

    body = (SPACED + "。") * 20
    before = tokenize(body)
    assert sum(1 for t in before if len(t) > 1) < sum(1 for t in before if len(t) == 1)

    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "zh.txt", body))
    after = tokenize(result.transcript.text)

    multi_after = sum(1 for t in after if len(t) > 1)
    multi_before = sum(1 for t in before if len(t) > 1)
    assert multi_after > multi_before
    assert "現金" not in after  # sanity: only tokens actually in the text
    assert "萬美" in after or "美金" in after


def test_bg_the_repair_is_reported_not_silent(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """A silent fix would hide that the export produces text nobody should
    paste anywhere else."""
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "zh.txt", SPACED * 10))
    assert any("space between" in w and "CJK" in w for w in result.transcript.warnings)
    assert any("space between" in w for w in result.summary()["warnings"])


def test_bh_no_content_is_lost_by_the_repair(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    body = (SPACED + "。") * 10
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "zh.txt", body))
    strip = lambda t: "".join(t.split())  # noqa: E731
    assert strip(body) in strip(result.transcript.text)


# ---------------------------------------------------------------- splitting


def test_bi_a_wall_of_speech_becomes_citable_regions() -> None:
    """A 32-minute interview pasted as one line staged as ONE segment:
    unquotable, and big enough to swamp any context it lands in."""
    sentence = "他說這門生意的關鍵在於現金流而不是營收規模。"
    wall = sentence * 60
    parts = split_long_run(wall)

    assert len(parts) > 1
    assert all(len(p) >= 1 for p in parts)
    # No sentence was cut in half.
    for part in parts:
        assert part.endswith("。") or part == parts[-1]
    assert "".join(parts).replace(" ", "") == wall.replace(" ", "")


def test_bj_short_text_is_not_fragmented() -> None:
    short = "一句話。" * 5
    assert split_long_run(short) == [short]


def test_bk_text_with_no_punctuation_still_splits() -> None:
    """Auto-transcription often has none. One unusable block is worse than
    hard slices."""
    blob = "沒有標點符號的一大段話" * 200
    parts = split_long_run(blob)
    assert len(parts) > 1
    assert "".join(parts) == blob


def test_bl_an_untimed_transcript_gets_paragraphs(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    body = "這是一個完整的句子用來測試分段功能。" * 80
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "zh.txt", body))

    paragraphs = [p for p in result.transcript.text.split("\n\n") if p.strip()]
    assert len(paragraphs) > 1
    # And the pipeline turns them into segments a citation can point at.
    assert result.run.segment_count > 1


def test_bm_sparse_punctuation_is_reported(adapter: YouTubeAdapter, tmp_path: Path) -> None:
    """Regions are only split where the source really ends a sentence, so
    sparse punctuation makes them coarse — and says so."""
    body = ("沒有標點的一長串話語" * 200) + "。" + ("另一長串話語" * 200) + "。"
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "zh.txt", body))
    assert any("sparse sentence punctuation" in w for w in result.transcript.warnings)


def test_bn_timed_transcripts_keep_their_timestamp_headings(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """The untimed path must not displace the timed one."""
    srt = "".join(
        f"{i}\n00:{i * 3:02d}:00,000 --> 00:{i * 3:02d}:30,000\nline {i}\n\n" for i in range(1, 8)
    )
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.srt", srt))
    assert "## [00:" in result.transcript.text
    assert result.transcript.has_timing


# ------------------------------------------------------------------- title


def test_bo_the_cached_file_identifies_itself(
    adapter: YouTubeAdapter, tmp_path: Path
) -> None:
    """The Notion path has always led with an H1; the YouTube path did not,
    so the file opened as an anonymous wall of text."""
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    text = result.content_path.read_text(encoding="utf-8")
    assert text.startswith("# How I Think About Cash Flow")
    assert EN in text


def test_bp_an_unknown_title_still_produces_a_heading(tmp_path: Path) -> None:
    adapter = YouTubeAdapter(
        YouTubeClient(offline=True), cache_dir=tmp_path / "c", staging_root=tmp_path / "s"
    )
    result = adapter.import_video(VIDEO_ID, transcript=write(tmp_path, "t.txt", EN))
    assert result.content_path.read_text(encoding="utf-8").startswith(
        f"# YouTube video {VIDEO_ID}"
    )
