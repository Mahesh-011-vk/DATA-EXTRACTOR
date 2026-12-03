from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import login_as


def test_user_profile_preferences_and_onboarding_persistence(test_env) -> None:
    app, _, _, world = test_env
    emp_cli, emp_csrf = login_as(app, world.emp_eng_1.email)

    me = emp_cli.get("/api/v1/auth/me")
    assert me.status_code == 200
    me_data = me.json()
    assert me_data["organization_name"] == world.org_a.name
    assert me_data["organization_slug"] == world.org_a.slug
    assert me_data["department_code"] == "ENG"
    assert me_data["preferences"] == {}

    # CSRF required on PATCH preferences
    assert emp_cli.patch("/api/v1/auth/preferences", json={"onboarding_completed": True}).status_code == 403

    updated = emp_cli.patch(
        "/api/v1/auth/preferences",
        headers={"X-CSRF-Token": emp_csrf},
        json={"onboarding_completed": True, "preferred_search_mode": "semantic"},
    )
    assert updated.status_code == 200
    assert updated.json()["preferences"] == {
        "onboarding_completed": True,
        "preferred_search_mode": "semantic",
    }

    # Re-login preserves persisted preference in DB
    emp_cli2, _ = login_as(app, world.emp_eng_1.email)
    me2 = emp_cli2.get("/api/v1/auth/me")
    assert me2.status_code == 200
    assert me2.json()["preferences"]["onboarding_completed"] is True


def test_document_library_filters_stats_category_principals_and_search_history(test_env) -> None:
    app, _, _, world = test_env
    eng_cli, eng_csrf = login_as(app, world.emp_eng_1.email)
    hr_cli, _ = login_as(app, world.emp_hr.email)
    rival_cli, _ = login_as(app, world.other_org_admin.email)

    # Upload with category and structured metadata (identifiers, names, addresses)
    up = eng_cli.post(
        "/api/v1/documents",
        headers={"X-CSRF-Token": eng_csrf},
        files={
            "file": (
                "msa_contract.txt",
                b"Agreement INV-2026-4091\nAuthorized Representative: Ann Kowalski\nAddress: 450 Market Street\nTotal: $50,000.00\n",
                "text/plain",
            )
        },
        data={"classification_level": "department", "category": "Contracts"},
    )
    assert up.status_code == 201, up.text
    up_data = up.json()
    assert up_data["category"] == "Contracts"
    assert up_data["owner_name"] == world.emp_eng_1.full_name
    assert up_data["department_code"] == "ENG"
    assert "INV-2026-4091" in up_data["fields"]["identifiers"]
    assert "Ann Kowalski" in up_data["fields"]["names"]
    assert any("450 Market Street" in a for a in up_data["fields"]["addresses"])

    # Stats scoped strictly by ACL
    eng_stats = eng_cli.get("/api/v1/documents/stats")
    assert eng_stats.status_code == 200
    assert eng_stats.json()["total_accessible"] == 1
    assert eng_stats.json()["can_view_quarantined"] is False

    hr_stats = hr_cli.get("/api/v1/documents/stats")
    assert hr_stats.status_code == 200
    assert hr_stats.json()["total_accessible"] == 0

    # Filters & sorting
    filtered = eng_cli.get("/api/v1/documents?category=Contracts&file_ext=txt&sort_by=original_filename&sort_dir=asc")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["category"] == "Contracts"

    # Share principals isolated to caller's org (never leaks rival org)
    principals = eng_cli.get("/api/v1/documents/principals")
    assert principals.status_code == 200
    p_emails = {u["email"] for u in principals.json()["users"]}
    assert world.emp_eng_2.email in p_emails
    assert world.other_org_admin.email not in p_emails

    rival_principals = rival_cli.get("/api/v1/documents/principals")
    assert rival_principals.status_code == 200
    assert {u["email"] for u in rival_principals.json()["users"]} == {world.other_org_admin.email}

    # Search history persists per user
    hist_empty = hr_cli.get("/api/v1/search/history")
    assert hist_empty.status_code == 200
    assert hist_empty.json() == []


def test_admin_overview_groups_jobs_and_health_components(test_env) -> None:
    app, _, _, world = test_env
    admin_cli, admin_csrf = login_as(app, world.admin.email)
    emp_cli, _ = login_as(app, world.emp_eng_1.email)

    # Employee rejected on admin endpoints
    assert emp_cli.get("/api/v1/admin/overview").status_code == 403
    assert emp_cli.get("/api/v1/admin/groups").status_code == 403
    assert emp_cli.get("/api/v1/admin/jobs").status_code == 403

    # Upload one doc so admin jobs / overview see real count
    up = admin_cli.post(
        "/api/v1/documents",
        headers={"X-CSRF-Token": admin_csrf},
        files={"file": ("policy.txt", b"POL-100 internal policy details.", "text/plain")},
        data={"classification_level": "public_internal", "category": "Policies"},
    )
    assert up.status_code == 201

    ov = admin_cli.get("/api/v1/admin/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["organization_name"] == world.org_a.name
    assert ov_data["documents_count"] == 1
    assert any(r["level"] == "public_internal" for r in ov_data["classification_rules"])

    groups = admin_cli.get("/api/v1/admin/groups")
    assert groups.status_code == 200
    assert len(groups.json()) == 1

    jobs = admin_cli.get("/api/v1/admin/jobs")
    assert jobs.status_code == 200
    assert len(jobs.json()) == 1
    assert jobs.json()[0]["filename"] == "policy.txt"

    # Extended readiness health exposes workers & search_index safely
    anon_cli = TestClient(app)
    rdy = anon_cli.get("/api/v1/health/ready")
    assert rdy.status_code == 200
    comps = rdy.json()["components"]
    assert "workers" in comps
    assert "search_index" in comps
    assert comps["search_index"]["status"] == "ok"
