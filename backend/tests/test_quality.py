"""Data quality reporting.

The dependency map is the part worth testing hardest. It is *measured* rather
than declared — blank one canonical metric and see what stops computing — and a
measurement that quietly returns nothing would make every downstream claim about
disabled features vacuous while looking like it worked.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pipelines.quality.coverage import (
    MetricCoverage,
    absent_metrics,
    dependency_map,
    impact_of_absence,
)
from pipelines.quality.report import (
    DEMO_SOURCE,
    coverage_checks,
    freshness_checks,
    integrity_checks,
)
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.analytics.intelligence import get_definitions
from app.analytics.metrics import DerivedMetric
from app.analytics.roles import SECONDARY_COVERAGE_FLOOR, get_roles
from app.models import FactDataQuality, FactPlayerSeasonStats
from app.schemas.canonical import CanonicalMetric
from app.services import quality_service as svc

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# The measured dependency map
# ---------------------------------------------------------------------------


class TestDependencyMap:
    def test_it_covers_every_canonical_metric(self) -> None:
        assert set(dependency_map()) == set(CanonicalMetric)

    def test_it_actually_found_dependencies(self) -> None:
        """A measurement that returned nothing would look like a clean bill of
        health while establishing nothing at all."""
        assert sum(len(v) for v in dependency_map().values()) > 50

    def test_neither_minutes_field_is_critical_on_its_own(self) -> None:
        """`minutes` and `recorded_minutes` are a fallback pair.

        The engine divides by the minutes the statistics cover where a provider
        supplies them and by total minutes otherwise, so blanking either alone
        changes nothing. Asserted because it is surprising, and because the
        one-at-a-time map cannot express what follows.
        """
        assert dependency_map()[CanonicalMetric.MINUTES] == frozenset()
        assert dependency_map()[CanonicalMetric.RECORDED_MINUTES] == frozenset()

    def test_a_ratio_depends_on_both_of_its_inputs(self) -> None:
        dependencies = dependency_map()
        assert DerivedMetric.PASS_COMPLETION in dependencies[CanonicalMetric.PASSES]
        assert DerivedMetric.PASS_COMPLETION in dependencies[CanonicalMetric.PASSES_COMPLETED]

    def test_metrics_nothing_depends_on_are_reported_as_such(self) -> None:
        """Not a defect — but a metric nothing computes from is worth knowing
        about, because losing it costs nothing downstream."""
        unused = {m for m, deps in dependency_map().items() if not deps}
        assert CanonicalMetric.STARTS in unused

    def test_penalties_taken_has_dependents(self) -> None:
        """A regression guard on the probe record.

        It once set `penalties_taken` equal to `shots`, so non-penalty shots was
        zero, `shot_conversion` and `shot_quality` divided by zero and were None
        in the baseline — and the measurement concluded, wrongly, that nothing
        depended on penalties at all.
        """
        assert dependency_map()[CanonicalMetric.PENALTIES_TAKEN]

    def test_every_derived_metric_is_reachable(self) -> None:
        """No derived metric may be invisible to the dependency measurement.

        One that never computes in the baseline looks exactly like one nothing
        depends on, and would be silently missing from every impact report.
        """
        reachable = {d for deps in dependency_map().values() for d in deps}
        assert set(DerivedMetric) - reachable == set()


class TestImpactOfAbsence:
    def test_no_absence_costs_nothing(self) -> None:
        impact = impact_of_absence(set())
        assert impact.derived_metrics == frozenset()
        assert impact.scores == frozenset()
        assert impact.roles == frozenset()

    def test_losing_both_minutes_fields_disables_everything(self) -> None:
        """Every per-90 divides by one of them, so losing both takes the whole
        analytical layer.

        This is the case that one-at-a-time measurement cannot see: each field
        alone is covered by the other, so unioning their individual results
        concludes that losing both costs nothing. `impact_of_absence` blanks the
        actual set instead, which is why this passes.
        """
        impact = impact_of_absence({CanonicalMetric.MINUTES, CanonicalMetric.RECORDED_MINUTES})
        assert len(impact.derived_metrics) > 25
        assert DerivedMetric.GOALS_PER90 in impact.derived_metrics
        assert impact.roles == frozenset(get_roles())
        assert impact.scores == frozenset(get_definitions())

    def test_losing_one_minutes_field_disables_nothing(self) -> None:
        """The fallback, stated as an outcome rather than as a mechanism."""
        assert impact_of_absence({CanonicalMetric.MINUTES}).roles == frozenset()
        assert impact_of_absence({CanonicalMetric.RECORDED_MINUTES}).roles == frozenset()

    def test_a_role_survives_a_loss_it_documented(self) -> None:
        """Roles that declare a `min_coverage` below 1.0 have decided, in
        writing, which component they can do without. The impact analysis must
        honour that or it over-reports: it once called all eleven roles touched
        by an absent metric lost, when nine of them renormalise and carry a
        caveat instead."""
        impact = impact_of_absence({CanonicalMetric.AERIAL_DUELS})
        assert "target_forward" not in impact.roles
        assert "defensive_stopper" not in impact.roles

    def test_the_two_roles_missing_their_defining_component_are_still_produced(
        self,
    ) -> None:
        """A reversed product decision, recorded where it can be checked.

        These two roles used to be switched off: progressive passing is what
        both names promise, so scoring them without it looked like measuring
        something else and calling it the role. They are now produced, because
        refusing withheld a useful comparison - a centre-back's passing volume
        and accuracy are supplied and are most of what the role is about - to
        avoid admitting an incomplete one.

        What makes that defensible is the next test, not this one. Being
        produced is only acceptable while the incompleteness is impossible to
        miss.
        """
        impact = impact_of_absence({CanonicalMetric.PROGRESSIVE_PASSES})
        assert "deep_lying_playmaker" not in impact.roles
        assert "ball_playing_centre_back" not in impact.roles

    def test_and_they_are_banded_limited_rather_than_compensated(self) -> None:
        """The condition the decision above rests on.

        Missing weight is renormalised across what remains, which is right -
        otherwise absent data would read as poor performance. It also means a
        score built from 60% of a definition is numerically indistinguishable
        from one built from all of it, so the coverage has to be carried
        separately and said out loud.
        """
        from app.analytics.roles import RoleCoverage, classify_role_coverage, load_roles

        roles = load_roles()

        for key, available in (
            ("ball_playing_centre_back", 0.60),
            ("deep_lying_playmaker", 0.70),
        ):
            role = roles[key]
            # The role's own historical floor no longer gates anything; the
            # question is whether what survives clears the one provisional
            # floor every role now shares.
            assert available >= SECONDARY_COVERAGE_FLOOR, (
                f"{key} would be refused a score it is meant to produce"
            )
            assert classify_role_coverage(available) is RoleCoverage.LIMITED, (
                f"{key} would be presented as a full-confidence role"
            )
            assert role.caveat, f"{key} is produced with no caveat at all"
            # The caveat is deliberately qualitative now. What is missing, and
            # how much weight it carried, is generated per player from what was
            # actually missing - see `RoleScore.availability_note`. Asserting a
            # hand-written percentage here would re-create the staleness that
            # change removed.
            assert "%" not in role.caveat, (
                f"{key} states a quantitative availability fact by hand, which is "
                f"exactly what went stale before"
            )

    def test_an_unused_metric_disables_nothing(self) -> None:
        impact = impact_of_absence({CanonicalMetric.STARTS})
        assert impact.roles == frozenset()
        assert impact.scores == frozenset()


# ---------------------------------------------------------------------------
# Coverage classification
# ---------------------------------------------------------------------------


def coverage(
    metric: CanonicalMetric, rows: int, populated: int, best: float = 0.0
) -> MetricCoverage:
    return MetricCoverage(
        metric=metric,
        rows=rows,
        populated=populated,
        best_group="GK" if best else None,
        best_group_coverage=best,
    )


class TestCoverageClassification:
    def test_full_coverage_is_complete(self) -> None:
        assert coverage(CanonicalMetric.MINUTES, 100, 100, 1.0).status == "complete"

    def test_nothing_populated_is_absent(self) -> None:
        assert coverage(CanonicalMetric.XG, 100, 0).status == "absent"

    def test_no_rows_is_unknown_not_absent(self) -> None:
        """An empty table tells you nothing about the provider."""
        assert coverage(CanonicalMetric.XG, 0, 0).status == "unknown"

    def test_a_goalkeeping_metric_is_position_specific_not_sparse(self) -> None:
        """The first version of this check reported saves as sparse at 12%,
        which is not a data problem — it is the share of players who are
        goalkeepers. A check that cries wolf on correct data gets ignored."""
        saves = coverage(CanonicalMetric.SAVES, 1000, 125, best=1.0)
        assert saves.status == "position_specific"
        assert saves.is_position_specific

    def test_genuinely_patchy_data_is_still_sparse(self) -> None:
        """The position-aware rule must not swallow a real gap: patchy
        everywhere, including where the metric belongs."""
        assert coverage(CanonicalMetric.TACKLES, 1000, 200, best=0.3).status == "sparse"

    def test_partial_coverage_is_distinguished_from_complete(self) -> None:
        assert coverage(CanonicalMetric.TACKLES, 1000, 800, best=0.8).status == "partial"

    def test_absent_metrics_are_extracted(self) -> None:
        rows = [
            coverage(CanonicalMetric.MINUTES, 100, 100, 1.0),
            coverage(CanonicalMetric.XG, 100, 0),
            coverage(CanonicalMetric.SAVES, 100, 12, best=1.0),
        ]
        assert absent_metrics(rows) == {CanonicalMetric.XG}


# ---------------------------------------------------------------------------
# The report, against the real database
# ---------------------------------------------------------------------------


class TestReportAgainstTheDatabase:
    def test_freshness_reports_per_source(self, db_session: Session) -> None:
        checks = freshness_checks(db_session)
        assert checks
        assert all(c.status in {"pass", "warn", "fail"} for c in checks)

    def test_coverage_checks_run(self, db_session: Session) -> None:
        checks = coverage_checks(db_session)
        names = {c.name for c in checks}
        assert "minutes_coverage" in names
        assert "metrics_absent" in names

    def test_a_market_only_source_is_not_failed_for_having_no_player_seasons(
        self, db_session: Session
    ) -> None:
        """The weekly failure that only got one chance to happen.

        Transfermarkt supplies valuations and transfers and no performance
        data - `build_loader` passes it `performance=None`. Scoped to it, this
        question has the correct answer `no rows`, which was reported as a
        failure and failed the refresh.

        It did that on 1 November, the first Transfermarkt run to reach the
        step after the repository went public, and would have done it every
        Sunday after. The failure also left candidate quality rows behind,
        which then held `/health` at 503 for three days.
        """
        checks = coverage_checks(db_session, source="transfermarkt")
        coverage = next(c for c in checks if c.name == "metric_coverage")
        assert coverage.status == "pass"
        assert coverage.explain is not None
        assert coverage.explain.code == "source_has_no_performance_data"
        assert coverage.explain.values == {"sources": "transfermarkt"}

    def test_a_source_that_should_have_them_and_has_none_still_fails(
        self, db_session: Session
    ) -> None:
        """The other half, and why this is a question about the source rather
        than a softened threshold.

        A FootyStats refresh that loaded nothing is a broken refresh, and an
        unscoped report finding nothing means nothing is being served.
        """
        for scope in ("footystats-that-loaded-nothing", "demo-that-loaded-nothing"):
            checks = coverage_checks(db_session, source=scope)
            coverage = next(c for c in checks if c.name == "metric_coverage")
            assert coverage.status == "fail", scope
            assert coverage.explain is not None
            assert coverage.explain.code == "no_rows", scope

    def test_integrity_checks_run(self, db_session: Session) -> None:
        names = {c.name for c in integrity_checks(db_session)}
        assert names == {
            "position_group_mapped",
            "no_orphan_stats",
            # Fabricated players must never share a comparison population
            # with real ones: similarity compares across competitions, so
            # demo data reaches real players even though percentiles
            # cannot.
            "fabricated_data_is_not_mixed_with_real",
        }

    def test_a_check_never_reports_an_unknown_status(self, db_session: Session) -> None:
        """The database constrains status to three values; a fourth would be
        rejected at write time, which is a bad place to find out."""
        from pipelines.quality.report import run

        assert all(c.status in {"pass", "warn", "fail"} for c in run(db_session))


class TestQualityService:
    def test_freshness_summarises_the_latest_run(self, db_session: Session) -> None:
        db_session.add_all(
            [
                FactDataQuality(
                    source="probe",
                    entity="e",
                    check_name="old",
                    status="fail",
                    record_count=1,
                    executed_at=datetime.now(UTC) - timedelta(days=3),
                ),
                FactDataQuality(
                    source="probe",
                    entity="e",
                    check_name="new",
                    status="pass",
                    record_count=1,
                    executed_at=datetime.now(UTC),
                ),
            ]
        )
        db_session.flush()

        probe = next(f for f in svc.freshness(db_session) if f.source == "probe")
        # Only the newest run counts: an old failure that has since been fixed
        # must not keep the page red.
        assert probe.checks_run == 1
        assert probe.failures == 0

    def test_only_the_newest_run_is_listed(self, db_session: Session) -> None:
        checks = svc.latest_checks(db_session)
        by_source: dict[str, set[datetime]] = {}
        for check in checks:
            by_source.setdefault(check.source, set()).add(check.executed_at)
        assert all(len(times) == 1 for times in by_source.values())

    def test_volumes_are_counted(self, db_session: Session) -> None:
        counts = svc.volumes(db_session)
        assert counts.players > 0
        assert counts.player_seasons > 0


class TestQualityEndpoint:
    def test_it_is_public(self, client: TestClient) -> None:
        """Transparency about the data is not gated behind an account."""
        client.cookies.clear()
        assert client.get("/api/v1/data-quality").status_code == 200

    def test_serialising_a_finding_keeps_its_code_and_its_values(self) -> None:
        """The serialiser itself, with no database in the way.

        The two tests below read whatever this developer's database happens to
        hold, and skip when it holds no coded check - which is honest, and is
        also why they cannot be the only cover. The mapping from a stored row
        to the sentence the page renders is asserted here, directly.
        """
        from app.api.v1.quality import _check_out
        from app.services.quality_service import CheckRecord

        record = CheckRecord(
            source="footystats",
            entity="fact_player_season_stats",
            check_name="minutes_coverage",
            status="pass",
            record_count=5383,
            detail="99.9% of player-seasons carry minutes",
            detail_message={"code": "minutes_coverage", "values": {"share": 0.999}},
            executed_at=datetime.now(UTC),
        )
        out = _check_out(record)
        assert out.detail_message is not None
        assert out.detail_message.code == "minutes_coverage"
        # The fraction, not "99.9%": the page decides whether that comma is a
        # comma, and a formatted string cannot be reformatted.
        assert out.detail_message.values == {"share": 0.999}
        assert out.detail == "99.9% of player-seasons carry minutes"

    def test_serialising_a_row_from_before_the_codes_gives_no_message(self) -> None:
        """Null, so the page falls back to the English it has.

        The shapes a JSON column can actually hold, rather than the one shape
        the pipeline writes: nothing stored, and a row whose code is missing or
        empty. Each must be None, because an empty code renders as a blank
        sentence where a finding used to be.
        """
        from app.api.v1.quality import _check_out
        from app.services.quality_service import CheckRecord

        for stored in (None, {}, {"values": {"share": 0.5}}, {"code": ""}):
            record = CheckRecord(
                source="footystats",
                entity="dim_player",
                check_name="position_group_mapped",
                status="warn",
                record_count=1,
                detail="7.2% of players have no position group",
                detail_message=stored,
                executed_at=datetime.now(UTC),
            )
            assert _check_out(record).detail_message is None, stored

    def test_a_finding_travels_as_a_code_the_reader_can_translate(self, client: TestClient) -> None:
        """The page is public and bilingual; this endpoint's prose was not.

        Every check recorded with a code must carry it through serialisation,
        because `detail` alone is a finished English sentence and the only way
        to translate one of those is to match it - which breaks the moment
        anybody improves the wording.
        """
        body = client.get("/api/v1/data-quality").json()
        coded = [c for c in body["checks"] if c.get("detail_message")]
        if not coded:
            pytest.skip("no check in this database carries a code yet")
        for check in coded:
            assert check["detail_message"]["code"], check["check_name"]
            assert isinstance(check["detail_message"]["values"], dict)
            # The English is kept, not replaced. A reader with no dictionary
            # for a new code still gets a sentence.
            assert check["detail"]

    def test_a_check_with_no_code_is_null_rather_than_empty(self, client: TestClient) -> None:
        """Rows recorded before the codes existed have none, and must say so.

        An empty `{code: "", values: {}}` renders as a blank sentence, which is
        worse than the English it replaced: the page would show nothing where
        it used to show a finding.
        """
        body = client.get("/api/v1/data-quality").json()
        for check in body["checks"]:
            message = check.get("detail_message")
            assert message is None or message["code"]

    def test_the_provider_evidence_carries_its_own_values(self, client: TestClient) -> None:
        """The three metrics FootyStats cannot supply.

        Their reasons cite field names and sample counts - "non-null in 0 of
        the 10,464 sampled records". Those numbers belong in the mapping that
        records the evidence, not copied into a dictionary on the other side
        where they would go stale silently.
        """
        body = client.get("/api/v1/data-quality").json()
        coded = [m for m in body["unavailable_detail"] if m.get("reason_message")]
        if not coded:
            pytest.skip("this provider's mapping records no reason values")
        for metric in coded:
            assert metric["reason_message"]["code"] == f"absent:{metric['metric']}"
            assert metric["reason_message"]["values"], metric["metric"]
            assert metric["reason"]

    def test_it_returns_what_the_page_needs(self, client: TestClient) -> None:
        body = client.get("/api/v1/data-quality").json()
        assert set(body) == {
            "meaning",
            "notice",
            "volumes",
            "sources",
            "checks",
            "identity",
            "identity_by_competition",
            "average_detailed_coverage_pct",
            "seasons_recording_more_than_played",
            "unavailable_metrics",
            # The same metrics with the profiling behind each absence, and -
            # separately - the ones the provider has no field for and the
            # system computes anyway. Two opposite facts that were reported
            # as one: non-penalty goals was listed as unavailable while
            # appearing on every forward's profile.
            "unavailable_detail",
            "derived_metrics",
            "analytics",
            # Where the FootyStats refresh has got to. `None` when no
            # generation exists yet, so the key is always present and the
            # value is what varies.
            "refresh",
            # Which generation `checks` describe, and the checks of any
            # candidate that has not reached readers - kept apart so the page
            # cannot show a staging generation's ticks above production's
            # data.
            "published_generation_id",
            "candidate",
            # Per source: published beside candidate, which is how the page
            # renders them.
            "providers",
        }
        assert body["volumes"]["players"] > 0

    def test_it_reports_reconciliation_without_implying_completeness(
        self, client: TestClient
    ) -> None:
        """Unmatched players are counted, not hidden.

        A player one source knows and the other does not is a player we know
        less about. Reporting only the matches would let the total read as a
        completeness nobody achieved.
        """
        identity = client.get("/api/v1/data-quality").json()["identity"]
        assert identity["players"] == identity["matched"] + identity["unmatched"]
        assert 0.0 <= identity["matched_share"] <= 1.0

    def test_it_says_whether_the_api_is_serving_current_data(self, client: TestClient) -> None:
        """The question the page exists to answer, and nothing else could.

        A load can succeed and the running API still serve the view it built at
        start-up, so "is_stale" is a fact about this process rather than about
        the data.
        """
        analytics = client.get("/api/v1/data-quality").json()["analytics"]
        assert isinstance(analytics["is_stale"], bool)
        assert analytics["players"] >= 0

    def test_the_served_figures_close_their_own_arithmetic(self, client: TestClient) -> None:
        """Three terms and the total, in one payload, with their units apart.

        `players` is one row per PLAYER; `excluded` and `superseded` count
        PLAYER-SEASONS. This endpoint and `/health` reported the first two with
        no unit anywhere, so they were added - and the sum, short by
        `superseded`, was differenced against another such sum a day older. It
        produced 610 player-seasons that no promotion had published.

        A reader closing the arithmetic had to subtract across two sections of
        this response, or two endpoints. Now the total is stated, and this test
        is what keeps it the sum of the parts rather than a fourth figure that
        can drift from them.
        """
        body = client.get("/api/v1/data-quality").json()
        analytics = body["analytics"]

        assert (
            analytics["players"] + analytics["excluded"] + analytics["superseded"]
            == analytics["player_seasons"]
        )
        if not analytics["is_stale"]:
            # The cross-check that matters: the view's own total against the
            # database's. Only meaningful while the view is current with it -
            # when it is stale the two SHOULD differ, which is what stale
            # means.
            assert analytics["player_seasons"] == body["volumes"]["player_seasons"]

    def test_it_exposes_no_credentials_or_internals(self, client: TestClient) -> None:
        """Operational, not privileged. A public page must not leak the estate."""
        raw = client.get("/api/v1/data-quality").text.lower()
        for forbidden in ("password", "postgres://", "postgresql://", "api_key", "token", "@"):
            assert forbidden not in raw, forbidden

    def test_the_caveat_travels_with_the_ticks(self, client: TestClient) -> None:
        """A wall of green could easily be read as "the analysis is correct"."""
        body = client.get("/api/v1/data-quality").json()
        assert "do not assess" in body["meaning"]

    def test_no_check_reports_an_unknown_status(self, client: TestClient) -> None:
        body = client.get("/api/v1/data-quality").json()
        assert all(c["status"] in {"pass", "warn", "fail"} for c in body["checks"])


class TestVerificationBeforePublishing:
    """Specification section 23: a failed validation publishes nothing.

    The loader's `--verify` runs this suite *inside* the load transaction and
    rolls back on any failure. These cover the detection half; the rollback
    itself is three lines in `load_providers.main` and was exercised against the
    real database by forcing a failure on a `--replace` load and confirming the
    row counts were unchanged afterwards.
    """

    @pytest.fixture
    def real_data_only(self, db_session: Session) -> Session:
        """The session, with demo rows dropped when real data sits beside them.

        Demo data beside real data is a deliberate failure of the quality suite,
        so a database holding both is never "healthy". These tests are about
        the verification mechanism, not about what happens to be loaded, so the
        demo rows are removed inside the session's transaction, which `db_session`
        rolls back; nothing is deleted from the database itself. A database with
        demo rows alone (as in CI) is left as it is.
        """
        sources = set(db_session.scalars(select(FactPlayerSeasonStats.source).distinct()))
        if sources - {DEMO_SOURCE}:
            db_session.execute(
                delete(FactPlayerSeasonStats).where(FactPlayerSeasonStats.source == DEMO_SOURCE)
            )
        return db_session

    def test_a_healthy_database_produces_no_failures(self, real_data_only: Session) -> None:
        from pipelines.quality.report import run

        db_session = real_data_only
        assert [c for c in run(db_session) if c.failed] == []

    def test_an_impossible_threshold_is_detected_as_a_failure(
        self, real_data_only: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """If this stopped failing, `--verify` would wave everything through
        and the section 23 guarantee would be vacuous."""
        import pipelines.quality.report as report

        db_session = real_data_only

        monkeypatch.setattr(report, "MIN_MINUTES_COVERAGE", 1.01)
        failures = [c for c in report.run(db_session) if c.failed]
        assert [c.name for c in failures] == ["minutes_coverage"]

    def test_warnings_alone_never_block_a_publish(self, db_session: Session) -> None:
        """Staleness and absent metrics are facts about a source, not faults in
        a refresh. Blocking on them would stop the pipeline for something no
        rerun can fix."""
        from pipelines.quality.report import run

        checks = run(db_session)
        assert all(not c.failed for c in checks if c.status == "warn")
