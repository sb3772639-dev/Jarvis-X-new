"use client";

/** HR & Recruitment — employees, leave, candidates. */
import { useState } from "react";
import { DataTable, useCreateDone, type Column } from "@/components/DataTable";
import { Badge, Button, Input, Select, Textarea } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";

type Tab = "employees" | "leave" | "candidates";

export default function HrPage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("employees");

  return (
    <div>
      <div className="mb-4 flex gap-2">
        {(["employees", "leave", "candidates"] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`jx-btn !py-1.5 !text-sm ${tab === t ? "jx-btn-primary" : "jx-btn-ghost"}`}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "employees" && <EmployeesTab canManage={can("hr.employee.manage")} />}
      {tab === "leave" && (
        <LeaveTab
          canCreate={can("hr.attendance.manage")}
          canDecide={can("approval.decide")}
        />
      )}
      {tab === "candidates" && <CandidatesTab canManage={can("hr.recruit.manage")} />}
    </div>
  );
}

/* -------------------------------------------------------------- employees */
type Employee = {
  id: string;
  employee_code: string;
  full_name: string;
  designation: string | null;
  email: string | null;
  status: string;
  join_date: string | null;
};

function EmployeesTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({
    employee_code: "", full_name: "", designation: "", email: "",
  });

  const columns: Column<Employee>[] = [
    { key: "code", header: "Code", render: (r) => (
      <span className="font-mono text-xs text-jx-muted">{r.employee_code}</span>
    )},
    { key: "name", header: "Employee", render: (r) => (
      <div>
        <div className="font-medium text-white">{r.full_name}</div>
        {r.designation ? <div className="text-xs text-jx-muted">{r.designation}</div> : null}
      </div>
    )},
    { key: "email", header: "Email", render: (r) => (
      <span className="text-sm text-jx-muted">{r.email ?? "—"}</span>
    )},
    { key: "join", header: "Joined", render: (r) => (
      <span className="text-sm text-jx-muted">{fmtDate(r.join_date)}</span>
    )},
    { key: "status", header: "Status", render: (r) => <Badge status={r.status} />},
  ];

  async function download(format: "xlsx" | "csv") {
    try {
      const { tokens } = await import("@/lib/api");
      const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";
      const res = await fetch(`${base}/hr/employees/export?format=${format}`, {
        headers: { Authorization: `Bearer ${tokens.access ?? ""}` },
      });
      if (!res.ok) throw new Error(`Export failed (HTTP ${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `employees.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (ex) {
      alert(ex instanceof Error ? ex.message : "Export failed");
    }
  }

  return (
    <div>
      <div className="mb-3 flex flex-wrap justify-end gap-2">
        <Button variant="ghost" onClick={() => void download("xlsx")}>
          ⬇ Export Excel (.xlsx)
        </Button>
        <Button variant="ghost" onClick={() => void download("csv")}>
          ⬇ Export CSV
        </Button>
      </div>
      <DataTable<Employee>
        title="Employees"
        subtitle="Company roster with status and designations — export as a workers sheet"
        endpoint="/hr/employees"
        columns={columns}
        searchField="full_name"
        statusField="status"
        statuses={["active", "probation", "on_leave", "terminated"]}
        canCreate={canManage}
        createLabel="+ Add employee"
        emptyTitle="No employees yet"
        emptyHint="Add your team members to start tracking leave and attendance."
        createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/hr/employees", { method: "POST", json: form });
              done();
            } catch (ex) {
              alert(ex instanceof ApiError ? ex.message : "Create failed");
            }
          }}
        >
          <Input label="Employee code" required placeholder="EMP-001"
            value={form.employee_code}
            onChange={(e) => setForm({ ...form, employee_code: e.target.value })} />
          <Input label="Full name" required value={form.full_name}
            onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          <Input label="Designation" value={form.designation}
            onChange={(e) => setForm({ ...form, designation: e.target.value })} />
          <Input label="Email" type="email" value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <div className="flex justify-end">
            <Button type="submit">Add employee</Button>
          </div>
        </form>
      }
      />
    </div>
  );
}

/* ------------------------------------------------------------------ leave */
type Leave = {
  id: string;
  employee_id: string;
  leave_type: string;
  start_date: string;
  end_date: string;
  status: string;
  reason: string | null;
};

function LeaveTab({ canCreate, canDecide }: { canCreate: boolean; canDecide: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({
    employee_id: "", leave_type: "annual",
    start_date: "", end_date: "", reason: "",
  });
  const [employees, setEmployees] = useState<{ id: string; full_name: string }[]>([]);
  const [loaded, setLoaded] = useState(false);

  const loadEmployees = async () => {
    if (loaded) return;
    try {
      const d = await api<{ items: { id: string; full_name: string }[] }>("/hr/employees");
      setEmployees(d.items ?? []);
      setLoaded(true);
    } catch { /* permission may block */ }
  };

  const columns: Column<Leave>[] = [
    { key: "type", header: "Type", render: (r) => (
      <Badge status="active" label={r.leave_type} />
    )},
    { key: "dates", header: "Dates", render: (r) => (
      <span className="text-sm text-jx-muted">
        {fmtDate(r.start_date)} → {fmtDate(r.end_date)}
      </span>
    )},
    { key: "reason", header: "Reason", render: (r) => (
      <span className="text-sm text-jx-muted">{r.reason ?? "—"}</span>
    )},
    { key: "status", header: "Status", render: (r) => <Badge status={r.status} />},
  ];

  return (
    <DataTable<Leave>
      title="Leave Requests"
      subtitle="Approve or reject time-off requests"
      endpoint="/hr/leave"
      columns={columns}
      statusField="status"
      statuses={["pending", "approved", "rejected", "cancelled"]}
      canCreate={canCreate}
      createLabel="+ Request leave"
      emptyTitle="No leave requests"
      emptyHint="Requests from employees will appear here for approval."
      onCreate={() => void loadEmployees()}
      rowActions={(r) =>
        canDecide && r.status === "pending" ? (
          <span className="space-x-2">
            <button
              className="text-xs text-zinc-400 hover:text-zinc-300"
              onClick={async () => {
                await api(`/hr/leave/${r.id}/decide`, {
                  method: "POST", json: { decision: "approved" },
                });
                done();
              }}
            >
              Approve
            </button>
            <button
              className="text-xs text-zinc-400 hover:text-zinc-300"
              onClick={async () => {
                await api(`/hr/leave/${r.id}/decide`, {
                  method: "POST", json: { decision: "rejected" },
                });
                done();
              }}
            >
              Reject
            </button>
          </span>
        ) : null
      }
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/hr/leave", { method: "POST", json: form });
              done();
            } catch (ex) {
              alert(ex instanceof ApiError ? ex.message : "Request failed");
            }
          }}
        >
          <Select label="Employee" required value={form.employee_id}
            onFocus={() => void loadEmployees()}
            onChange={(e) => setForm({ ...form, employee_id: e.target.value })}>
            <option value="">Select employee…</option>
            {employees.map((emp) => (
              <option key={emp.id} value={emp.id}>{emp.full_name}</option>
            ))}
          </Select>
          <Select label="Type" value={form.leave_type}
            onChange={(e) => setForm({ ...form, leave_type: e.target.value })}>
            {["annual", "sick", "unpaid", "parental", "other"].map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </Select>
          <div className="grid grid-cols-2 gap-3">
            <Input label="From" type="date" required value={form.start_date}
              onChange={(e) => setForm({ ...form, start_date: e.target.value })} />
            <Input label="To" type="date" required value={form.end_date}
              onChange={(e) => setForm({ ...form, end_date: e.target.value })} />
          </div>
          <Textarea label="Reason" rows={2} value={form.reason}
            onChange={(e) => setForm({ ...form, reason: e.target.value })} />
          <div className="flex justify-end">
            <Button type="submit">Submit request</Button>
          </div>
        </form>
      }
    />
  );
}

/* ------------------------------------------------------------- candidates */
type Candidate = {
  id: string;
  full_name: string;
  job_title: string | null;
  email: string | null;
  stage: string | null;
  ai_score: number | null;
};

function CandidatesTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({ full_name: "", job_title: "", email: "" });

  const columns: Column<Candidate>[] = [
    { key: "name", header: "Candidate", render: (r) => (
      <div>
        <div className="font-medium text-white">{r.full_name}</div>
        {r.job_title ? <div className="text-xs text-jx-muted">{r.job_title}</div> : null}
      </div>
    )},
    { key: "email", header: "Email", render: (r) => (
      <span className="text-sm text-jx-muted">{r.email ?? "—"}</span>
    )},
    { key: "score", header: "AI score", render: (r) => (
      <span className="text-sm text-jx-muted">
        {r.ai_score != null ? `${r.ai_score}/100` : "—"}
      </span>
    )},
    { key: "stage", header: "Stage", render: (r) => (
      <Badge status={r.stage === "hired" ? "won" : r.stage === "rejected" ? "lost" : "pending"}
             label={r.stage ?? "applied"} />
    )},
  ];

  return (
    <DataTable<Candidate>
      title="Recruitment Pipeline"
      subtitle="Candidates applying to your open roles"
      endpoint="/hr/candidates"
      columns={columns}
      searchField="full_name"
      statusField="stage"
      statuses={["applied", "screening", "interview", "offer", "hired", "rejected"]}
      canCreate={canManage}
      createLabel="+ Add candidate"
      emptyTitle="No candidates yet"
      emptyHint="Add applicants to move them through your hiring pipeline."
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/hr/candidates", { method: "POST", json: form });
              done();
            } catch (ex) {
              alert(ex instanceof ApiError ? ex.message : "Create failed");
            }
          }}
        >
          <Input label="Name" required value={form.full_name}
            onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          <Input label="Job title" value={form.job_title}
            onChange={(e) => setForm({ ...form, job_title: e.target.value })} />
          <Input label="Email" type="email" value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <div className="flex justify-end">
            <Button type="submit">Add candidate</Button>
          </div>
        </form>
      }
    />
  );
}
