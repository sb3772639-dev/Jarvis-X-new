"""File Room — folders, move/rename, sheet previews, workers-sheet export."""
from __future__ import annotations

import io
import uuid

import openpyxl


def _xlsx_bytes(rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Workers"
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def test_folder_lifecycle_and_isolation(client, owner):
    h = owner["headers"]

    # create root + child
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "Contracts"}, headers=h)
    assert r.status_code == 201, r.text
    parent = r.json()
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "2026", "parent_id": parent["id"]},
                          headers=h)
    assert r.status_code == 201, r.text
    child = r.json()
    assert child["parent_id"] == parent["id"]

    # duplicate sibling name blocked
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "contracts", "parent_id": None},
                          headers=h)
    assert r.status_code == 422

    # path traversal in name blocked
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "../etc"}, headers=h)
    assert r.status_code == 422

    # list
    r = await client.get("/api/v1/documents/folders", headers=h)
    names = {f["name"] for f in r.json()}
    assert {"Contracts", "2026"} <= names

    # rename
    r = await client.patch(f"/api/v1/documents/folders/{parent['id']}",
                           json={"name": "Legal"}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "Legal"

    # cycle guard: parent cannot move under its own child
    r = await client.patch(f"/api/v1/documents/folders/{parent['id']}",
                           json={"parent_id": child["id"]}, headers=h)
    assert r.status_code == 422

    # isolation: another org can't see or delete these folders
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Other {suffix}",
        "email": f"other-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Other",
    })
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get("/api/v1/documents/folders", headers=h2)
    assert parent["id"] not in {f["id"] for f in r.json()}
    r = await client.delete(f"/api/v1/documents/folders/{parent['id']}",
                            headers=h2)
    assert r.status_code == 404


async def test_upload_move_filter_and_folder_delete(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "Reports"}, headers=h)
    folder = r.json()

    # upload into the folder
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("q1.txt", io.BytesIO(b"Q1 numbers"), "text/plain")},
        data={"folder_id": folder["id"]}, headers=h,
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["folder_id"] == folder["id"]

    # upload to root
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("root.txt", io.BytesIO(b"root file"), "text/plain")},
        headers=h,
    )
    root_doc = r.json()
    assert root_doc["folder_id"] is None

    # filters
    r = await client.get(f"/api/v1/documents?folder_id={folder['id']}",
                         headers=h)
    assert [d["id"] for d in r.json()] == [doc["id"]]
    r = await client.get("/api/v1/documents?folder_id=root", headers=h)
    ids = {d["id"] for d in r.json()}
    assert doc["id"] not in ids and root_doc["id"] in ids

    # move root_doc into the folder via PATCH
    r = await client.patch(f"/api/v1/documents/{root_doc['id']}",
                           json={"folder_id": folder["id"]}, headers=h)
    assert r.status_code == 200 and r.json()["folder_id"] == folder["id"]

    # rename via PATCH
    r = await client.patch(f"/api/v1/documents/{root_doc['id']}",
                           json={"name": "renamed.txt"}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "renamed.txt"

    # non-empty delete refuses without force (files preserved)
    r = await client.delete(f"/api/v1/documents/folders/{folder['id']}",
                            headers=h)
    assert r.status_code == 409
    r = await client.get(f"/api/v1/documents/{doc['id']}", headers=h)
    assert r.status_code == 200  # file survived

    # force=1: files promoted to root, folder gone
    r = await client.delete(
        f"/api/v1/documents/folders/{folder['id']}?force=1", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["files_moved_to_root"] == 2
    r = await client.get("/api/v1/documents?folder_id=root", headers=h)
    assert {d["id"] for d in r.json()} >= {doc["id"], root_doc["id"]}
    r = await client.get("/api/v1/documents/folders", headers=h)
    assert folder["id"] not in {f["id"] for f in r.json()}


async def test_excel_upload_sheet_preview(client, owner):
    h = owner["headers"]
    content = _xlsx_bytes([
        ["Name", "Role", "Salary"],
        ["Ali", "Engineer", 5000],
        ["Sara", "Designer", 4200],
    ])
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("workers.xlsx", io.BytesIO(content),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=h,
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["has_sheet"] is True

    r = await client.get(f"/api/v1/documents/{doc['id']}/preview", headers=h)
    assert r.status_code == 200, r.text
    sheets = r.json()["sheets"]
    assert sheets[0]["name"] == "Workers"
    assert sheets[0]["rows"][0] == ["Name", "Role", "Salary"]
    assert sheets[0]["rows"][1][0] == "Ali"
    assert sheets[0]["rows"][1][2] == 5000  # int, not 5000.0

    # txt files honestly say no preview
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("plain.txt", io.BytesIO(b"hello"), "text/plain")},
        headers=h,
    )
    r = await client.get(f"/api/v1/documents/{r.json()['id']}/preview",
                         headers=h)
    assert r.status_code == 409
    assert r.json()["type"] == "no-preview"


async def test_csv_upload_and_workers_sheet_export(client, owner):
    h = owner["headers"]

    # CSV preview
    csv_bytes = "Name,Shift\nAli,morning\nSara,evening\n".encode("utf-8")
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("shifts.csv", io.BytesIO(csv_bytes), "text/csv")},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["has_sheet"] is True
    r = await client.get(f"/api/v1/documents/{r.json()['id']}/preview",
                         headers=h)
    rows = r.json()["sheets"][0]["rows"]
    assert rows[0] == ["Name", "Shift"] and rows[1] == ["Ali", "morning"]

    # seed one employee for the export
    r = await client.post("/api/v1/hr/employees", json={
        "employee_code": "EMP-1", "full_name": "Test Worker",
        "designation": "Operator", "base_salary": 3000,
    }, headers=h)
    assert r.status_code in (200, 201), r.text

    # xlsx export — real workbook magic bytes
    r = await client.get("/api/v1/hr/employees/export?format=xlsx", headers=h)
    assert r.status_code == 200, r.text
    assert r.content[:2] == b"PK"  # zip = real xlsx
    assert "attachment" in r.headers.get("content-disposition", "")
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    ws = wb.active
    header = [c.value for c in ws[1]]
    assert header[0] == "Employee Code" and "Base Salary" in header
    values = [c.value for c in ws[2]]
    assert "EMP-1" in values and "Test Worker" in values

    # csv export — UTF-8 BOM so Excel shows Urdu/accents correctly
    r = await client.get("/api/v1/hr/employees/export?format=csv", headers=h)
    assert r.status_code == 200
    assert r.content[:3] == b"\xef\xbb\xbf"
    assert b"EMP-1" in r.content


async def test_content_search_and_auto_categorize(client, owner):
    h = owner["headers"]

    # (a) auto-categorize: default "general" + invoice keywords → invoice
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("bill-march.txt", io.BytesIO(
            b"INVOICE No 4471 - Acme Corp, amount due 5000"), "text/plain")},
        headers=h,
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["category"] == "invoice"
    assert doc["auto_categorized"] is True

    # explicit category is never overridden
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("bill-two.txt", io.BytesIO(b"INVOICE 993"), "text/plain")},
        data={"category": "report"}, headers=h,
    )
    assert r.json()["category"] == "report"
    assert r.json()["auto_categorized"] is False

    # (b) content search hits extracted text, not just the filename
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("notes.txt", io.BytesIO(
            b"quarterly secret-token-xyzzy discussion"), "text/plain")},
        headers=h,
    )
    assert r.status_code == 201
    r = await client.get("/api/v1/documents?q=secret-token-xyzzy", headers=h)
    assert r.status_code == 200
    assert any(d["name"] == "notes.txt" for d in r.json())
    # filename alone would NOT match this query
    r = await client.get("/api/v1/documents?q=zzz-no-such-string", headers=h)
    assert r.json() == []

    # (c) content search hits Excel sheet cells too
    content = _xlsx_bytes([
        ["Item", "Code"],
        ["Bolt", "zz-sheet-cell-7788"],
    ])
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("stock.xlsx", io.BytesIO(content),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=h,
    )
    assert r.status_code == 201
    r = await client.get("/api/v1/documents?q=zz-sheet-cell-7788", headers=h)
    assert any(d["name"] == "stock.xlsx" for d in r.json()), "sheet_data not searched"


async def test_agent_file_tools(client, owner):
    """Batch 2: Jarvis can browse folders and read file content himself."""
    from app.core.database import SessionLocal
    from app.modules.agents.orchestrator import (
        ToolContext, t_list_folders, t_read_document, t_search_documents,
    )

    h = owner["headers"]
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    org_id, user_id = me["organization"]["id"], me["user"]["id"]

    # seed: a folder with an Excel file in it
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "AgentShelf"}, headers=h)
    folder = r.json()
    content = _xlsx_bytes([["Dept", "Budget"], ["R&D", 12000]])
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("budget.xlsx", io.BytesIO(content),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"folder_id": folder["id"]}, headers=h,
    )
    assert r.status_code == 201, r.text

    async with SessionLocal() as db:
        ctx = ToolContext(db=db, org_id=org_id, user_id=user_id, role="owner")

        # list_folders → real tree path + file count
        folders = await t_list_folders(ctx)
        mine = next(f for f in folders if f["path"] == "AgentShelf")
        assert mine["file_count"] == 1

        # content search finds the file via its name/content
        hits = await t_search_documents(ctx, "budget")
        assert any(x["name"] == "budget.xlsx" for x in hits)

        # read_document → actual sheet content
        out = await t_read_document(ctx, name="budget")
        assert out["found"] is True
        assert out["kind"] == "sheet"
        assert out["sheets"][0]["rows"][1] == ["R&D", 12000]

        # honest miss
        miss = await t_read_document(ctx, name="does-not-exist")
        assert miss["found"] is False

        # text document read
        r = await client.post(
            "/api/v1/documents",
            files={"file": ("policy-draft.txt", io.BytesIO(
                b"The leave policy allows 20 days per year."), "text/plain")},
            headers=h,
        )
        assert r.status_code == 201
        out = await t_read_document(ctx, name="policy-draft")
        assert out["kind"] == "text"
        assert "leave policy" in out["text"]


def test_heuristic_routes_file_room_goals():
    """Batch 2: fast local routing — no LLM round-trip for file questions."""
    from app.modules.agents.orchestrator import SPECIALISTS, heuristic_tool

    doc_spec = SPECIALISTS["document"]

    # a named file + read intent → read_document with the real filename
    h = heuristic_tool(
        "inventory.xlsx ka content padh ke batao", doc_spec)
    assert h is not None
    assert h[0] == "read_document"
    assert h[1]["name"].lower().startswith("inventory.xlsx")

    # folders + browse intent → list_folders (NOT the local list_dir)
    h = heuristic_tool("File room ke folders dikhao", doc_spec)
    assert h is not None
    assert h[0] == "list_folders"

    # singular "folder dikhao" keeps its old meaning (local directory)
    h = heuristic_tool("folder dikhao", doc_spec)
    assert h is not None
    assert h[0] == "computer_control"
    assert h[1]["action"] == "list_dir"

    # a specialist WITHOUT the tools must not get a dead plan
    no_tools = SPECIALISTS["crm"]  # no read_document/list_folders
    h = heuristic_tool("budget.xlsx ka content dikhao", no_tools)
    assert h is None or h[0] != "read_document"


def test_route_agent_sends_file_goals_to_document_specialist():
    """A goal naming a real file must reach the spec that has the tools.

    "inventory.xlsx" used to trip the stock/inventory triggers and land on
    a specialist without read_document → dead plan / wrong tool.
    """
    from app.modules.agents.orchestrator import route_agent

    assert route_agent(
        "inventory.xlsx ka content padh ke batao").name == "document"
    assert route_agent("Q1 report.pdf summarize karo").name == "document"
    # folders question also belongs to the file-room specialist
    assert route_agent("File room ke folders dikhao").name == "document"
