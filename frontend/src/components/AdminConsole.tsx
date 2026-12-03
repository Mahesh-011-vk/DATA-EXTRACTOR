import { FormEvent, useCallback, useEffect, useId, useState } from 'react';
import {
  Activity,
  Building2,
  CheckCircle2,
  Clock3,
  FileCheck,
  LoaderCircle,
  Plus,
  RefreshCw,
  ShieldCheck,
  Users,
} from 'lucide-react';
import {
  AdminIngestionJob,
  AdminOverview,
  ApiError,
  AuditLogRecord,
  DepartmentRecord,
  GroupRecord,
  SystemReadiness,
  UserProfile,
  addAdminGroupMember,
  createAdminDepartment,
  createAdminGroup,
  createAdminUser,
  fetchAdminAuditLogs,
  fetchAdminGroups,
  fetchAdminJobs,
  fetchAdminOverview,
  fetchAdminUsers,
  fetchSystemReadiness,
  listDepartments,
} from '../api/client';
import {
  HealthLabel,
  deriveSystemHealth,
  formatRoleLabel,
  formatShortDate,
  isAdminRole,
} from '../constants/productCopy';
import { EnterpriseDialog } from './EnterpriseUi';

type AdminTab = 'health' | 'users' | 'org' | 'jobs' | 'audit';

function healthToneClass(status: HealthLabel): string {
  switch (status) {
    case 'Operational':
      return 'ent-tone-success';
    case 'Degraded':
      return 'ent-tone-warning';
    case 'Unavailable':
      return 'ent-tone-danger';
    default:
      return 'ent-tone-neutral';
  }
}

export function AdminConsole({
  user,
  liveApiOnline,
  initialReadiness,
  onReadinessUpdated,
  onDepartmentsUpdated,
}: {
  user: UserProfile;
  liveApiOnline: boolean;
  initialReadiness: SystemReadiness | null;
  onReadinessUpdated: (r: SystemReadiness | null) => void;
  onDepartmentsUpdated: () => Promise<void> | void;
}) {
  const newEmailId = useId();
  const newNameId = useId();
  const newPassId = useId();
  const newRoleId = useId();
  const newDeptId = useId();

  const [tab, setTab] = useState<AdminTab>('health');
  const [readiness, setReadiness] = useState<SystemReadiness | null>(initialReadiness);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [departments, setDepartments] = useState<DepartmentRecord[]>([]);
  const [groups, setGroups] = useState<GroupRecord[]>([]);
  const [jobs, setJobs] = useState<AdminIngestionJob[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Create user modal
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [newUserEmail, setNewUserEmail] = useState('');
  const [newUserFullName, setNewUserFullName] = useState('');
  const [newUserPassword, setNewUserPassword] = useState('');
  const [newUserRole, setNewUserRole] = useState('employee');
  const [newUserDeptId, setNewUserDeptId] = useState('');

  // Create department & group inline forms
  const [deptName, setDeptName] = useState('');
  const [deptCode, setDeptCode] = useState('');
  const [groupName, setGroupName] = useState('');
  const [memberGroupId, setMemberGroupId] = useState('');
  const [memberUserId, setMemberUserId] = useState('');

  const canManageUsers = user.role === 'system_admin' || user.role === 'department_admin';
  const isSysAdmin = user.role === 'system_admin';
  const canReadAudit = user.role === 'system_admin' || user.role === 'read_only_auditor';

  const loadAdminData = useCallback(async () => {
    if (!isAdminRole(user.role)) return;
    setLoading(true);
    setError('');
    try {
      const [rdy, ov, uList, dList, gList, jList] = await Promise.all([
        fetchSystemReadiness(),
        fetchAdminOverview(),
        fetchAdminUsers(),
        listDepartments(),
        fetchAdminGroups(),
        fetchAdminJobs(40),
      ]);
      setReadiness(rdy);
      onReadinessUpdated(rdy);
      setOverview(ov);
      setUsers(uList);
      setDepartments(dList);
      setGroups(gList);
      setJobs(jList);
      if (gList.length > 0 && !memberGroupId) setMemberGroupId(gList[0].id);
      if (uList.length > 0 && !memberUserId) setMemberUserId(uList[0].id);
      if (canReadAudit) {
        const logs = await fetchAdminAuditLogs(60);
        setAuditLogs(logs);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load administration data.');
    } finally {
      setLoading(false);
    }
  }, [user.role, canReadAudit, memberGroupId, memberUserId, onReadinessUpdated]);

  useEffect(() => {
    void loadAdminData();
  }, [loadAdminData]);

  if (!isAdminRole(user.role)) {
    return (
      <section className="dedicated-white-panel">
        <h2>Administration</h2>
        <p className="muted-caption">
          Administrator or auditor permissions are required to view organization administration and audit logs.
        </p>
      </section>
    );
  }

  const healthSummary = deriveSystemHealth(readiness, liveApiOnline);

  const handleCreateUser = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      await createAdminUser({
        email: newUserEmail.trim(),
        full_name: newUserFullName.trim(),
        password: newUserPassword,
        role_name: newUserRole,
        department_id: newUserDeptId || null,
      });
      setNewUserEmail('');
      setNewUserFullName('');
      setNewUserPassword('');
      setUserModalOpen(false);
      setNotice('User account created and audited.');
      await loadAdminData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create user.');
    }
  };

  const handleCreateDept = async (e: FormEvent) => {
    e.preventDefault();
    if (!deptName.trim() || !deptCode.trim()) return;
    setError('');
    try {
      await createAdminDepartment({ name: deptName.trim(), code: deptCode.trim() });
      setDeptName('');
      setDeptCode('');
      setNotice('Department created.');
      await loadAdminData();
      await onDepartmentsUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create department.');
    }
  };

  const handleCreateGroup = async (e: FormEvent) => {
    e.preventDefault();
    if (!groupName.trim()) return;
    setError('');
    try {
      await createAdminGroup({ name: groupName.trim() });
      setGroupName('');
      setNotice('Group created.');
      await loadAdminData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create group.');
    }
  };

  const handleAddGroupMember = async (e: FormEvent) => {
    e.preventDefault();
    if (!memberGroupId || !memberUserId) return;
    setError('');
    try {
      await addAdminGroupMember(memberGroupId, memberUserId);
      setNotice('Added member to group.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not add user to group.');
    }
  };

  return (
    <div className="workspace-stack">
      <section className="dedicated-white-panel" aria-labelledby="admin-heading">
        <div className="dedicated-view-header">
          <div>
            <h2 id="admin-heading">Administration &amp; System Health</h2>
            <p className="rag-subtitle">
              Real-time infrastructure status, user management, permissions, background processing queue, and audit logs.
            </p>
          </div>
          <button
            type="button"
            className="dedicated-pill-btn"
            disabled={loading}
            onClick={() => void loadAdminData()}
          >
            <RefreshCw size={13} className={loading ? 'spin' : ''} aria-hidden="true" />
            <span>Refresh Status</span>
          </button>
        </div>

        <div className="ent-tablist" role="tablist" aria-label="Administration sections">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'health'}
            className={`ent-tab-btn ${tab === 'health' ? 'active' : ''}`}
            onClick={() => setTab('health')}
          >
            <Activity size={13} aria-hidden="true" /> System Health
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'users'}
            className={`ent-tab-btn ${tab === 'users' ? 'active' : ''}`}
            onClick={() => setTab('users')}
          >
            <Users size={13} aria-hidden="true" /> Users &amp; Roles
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'org'}
            className={`ent-tab-btn ${tab === 'org' ? 'active' : ''}`}
            onClick={() => setTab('org')}
          >
            <Building2 size={13} aria-hidden="true" /> Departments, Groups &amp; Rules
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'jobs'}
            className={`ent-tab-btn ${tab === 'jobs' ? 'active' : ''}`}
            onClick={() => setTab('jobs')}
          >
            <Clock3 size={13} aria-hidden="true" /> Processing Queue ({jobs.length})
          </button>
          {canReadAudit && (
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'audit'}
              className={`ent-tab-btn ${tab === 'audit' ? 'active' : ''}`}
              onClick={() => setTab('audit')}
            >
              <FileCheck size={13} aria-hidden="true" /> Audit Logs
            </button>
          )}
        </div>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
          </div>
        )}
        {notice && (
          <div className="success-banner" role="status">
            <CheckCircle2 size={14} aria-hidden="true" />
            <span>{notice}</span>
          </div>
        )}

        {tab === 'health' && (
          <div className="workspace-stack">
            <div className="health-banner-row">
              <div>
                <strong>Overall Service Status:</strong>{' '}
                <span className={`ent-status-pill ${healthToneClass(healthSummary.overall)}`}>
                  {healthSummary.overall}
                </span>
              </div>
              {overview && (
                <span className="muted-caption">
                  Org: <strong>{overview.organization_name}</strong> · Users: {overview.users_count} · Docs: {overview.documents_count} · Indexed jobs: {overview.indexed_jobs}
                </span>
              )}
            </div>

            <div className="health-grid">
              {healthSummary.items.map((svc) => (
                <div key={svc.id} className="health-card">
                  <div className="health-card-top">
                    <strong>{svc.label}</strong>
                    <span className={`ent-status-pill ${healthToneClass(svc.status)}`}>{svc.status}</span>
                  </div>
                  <p>{svc.detail}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {tab === 'users' && (
          <div className="workspace-stack">
            <div className="section-head-row">
              <div>
                <h3 className="subhead-md">Organization Accounts ({users.length})</h3>
                <p className="muted-caption">Every account creation and role change is logged for security auditing.</p>
              </div>
              {canManageUsers && (
                <button type="button" className="action-capsule-black" onClick={() => setUserModalOpen(true)}>
                  <Plus size={14} aria-hidden="true" /> Create User Account
                </button>
              )}
            </div>

            <div className="table-wrapper" tabIndex={0} role="region" aria-label="Organization users">
              <table className="ent-table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Email</th>
                    <th scope="col">Role</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <th scope="row">{u.full_name}</th>
                      <td data-label="Email">{u.email}</td>
                      <td data-label="Role">{formatRoleLabel(u.role)}</td>
                      <td data-label="Status">
                        <span className={`ent-status-pill ${u.is_active ? 'ent-tone-success' : 'ent-tone-danger'}`}>
                          {u.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {overview && (
              <div>
                <h3 className="subhead-md">Platform Roles &amp; Permissions</h3>
                <div className="health-grid">
                  {overview.roles.map((r) => (
                    <div key={r.id} className="health-card">
                      <strong>{formatRoleLabel(r.name)}</strong>
                      <p>{r.description}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {tab === 'org' && (
          <div className="workspace-stack">
            {overview && (
              <div className="admin-org-summary">
                <div>
                  <span className="meta-k">Organization</span>
                  <strong>{overview.organization_name} ({overview.organization_slug})</strong>
                </div>
                <div>
                  <span className="meta-k">Document Retention</span>
                  <strong>{overview.retention_days} days</strong>
                </div>
                <div>
                  <span className="meta-k">Departments / Groups</span>
                  <strong>{overview.departments_count} / {overview.groups_count}</strong>
                </div>
              </div>
            )}

            <div className="help-two-col">
              <div className="card-subtle">
                <h3 className="subhead-md">Departments ({departments.length})</h3>
                <ul className="version-list" role="list">
                  {departments.map((d) => (
                    <li key={d.id} className="version-row">
                      <strong>{d.name}</strong>
                      <span className="meta-chip subtle">{d.code}</span>
                    </li>
                  ))}
                </ul>
                {isSysAdmin && (
                  <form className="inline-create-form" onSubmit={handleCreateDept}>
                    <input
                      type="text"
                      className="ent-input"
                      placeholder="Department name"
                      aria-label="New department name"
                      value={deptName}
                      onChange={(e) => setDeptName(e.target.value)}
                    />
                    <input
                      type="text"
                      className="ent-input"
                      style={{ maxWidth: '110px' }}
                      placeholder="Code (FIN)"
                      aria-label="New department code"
                      value={deptCode}
                      onChange={(e) => setDeptCode(e.target.value)}
                    />
                    <button type="submit" className="dedicated-pill-btn primary">
                      Add Department
                    </button>
                  </form>
                )}
              </div>

              <div className="card-subtle">
                <h3 className="subhead-md">Access Groups ({groups.length})</h3>
                <ul className="version-list" role="list">
                  {groups.length > 0 ? (
                    groups.map((g) => (
                      <li key={g.id} className="version-row">
                        <strong>{g.name}</strong>
                        <span className="muted-caption">{formatShortDate(g.created_at)}</span>
                      </li>
                    ))
                  ) : (
                    <li className="muted-caption">No access groups created yet.</li>
                  )}
                </ul>
                {canManageUsers && (
                  <>
                    <form className="inline-create-form" onSubmit={handleCreateGroup}>
                      <input
                        type="text"
                        className="ent-input"
                        placeholder="New group name (e.g. Finance Reviewers)"
                        aria-label="New group name"
                        value={groupName}
                        onChange={(e) => setGroupName(e.target.value)}
                      />
                      <button type="submit" className="dedicated-pill-btn primary">
                        Create Group
                      </button>
                    </form>

                    {groups.length > 0 && users.length > 0 && (
                      <form className="inline-create-form" onSubmit={handleAddGroupMember}>
                        <select
                          aria-label="Select group"
                          className="ent-select"
                          value={memberGroupId}
                          onChange={(e) => setMemberGroupId(e.target.value)}
                        >
                          {groups.map((g) => (
                            <option key={g.id} value={g.id}>
                              {g.name}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="Select user to add"
                          className="ent-select"
                          value={memberUserId}
                          onChange={(e) => setMemberUserId(e.target.value)}
                        >
                          {users.map((u) => (
                            <option key={u.id} value={u.id}>
                              {u.full_name}
                            </option>
                          ))}
                        </select>
                        <button type="submit" className="dedicated-pill-btn">
                          Add Member
                        </button>
                      </form>
                    )}
                  </>
                )}
              </div>
            </div>

            {overview && (
              <div>
                <h3 className="subhead-md">
                  <ShieldCheck size={15} aria-hidden="true" /> Classification Access Rules
                </h3>
                <div className="health-grid">
                  {overview.classification_rules.map((rule) => (
                    <div key={rule.level} className="health-card">
                      <strong>{rule.label} ({rule.level})</strong>
                      <p>{rule.summary}</p>
                      <small className="muted-caption">{rule.access_rule}</small>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {tab === 'jobs' && (
          <div className="table-wrapper" tabIndex={0} role="region" aria-label="Document processing jobs">
            <table className="ent-table">
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Version</th>
                  <th scope="col">Stage</th>
                  <th scope="col">Status</th>
                  <th scope="col">Progress</th>
                  <th scope="col">Updated</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id}>
                    <th scope="row">{j.filename}</th>
                    <td data-label="Version">v{j.version_number}</td>
                    <td data-label="Stage">{j.current_stage}</td>
                    <td data-label="Status">
                      <span
                        className={`ent-status-pill ${
                          j.status === 'indexed'
                            ? 'ent-tone-success'
                            : j.status === 'failed'
                            ? 'ent-tone-danger'
                            : j.status === 'quarantined'
                            ? 'ent-tone-warning'
                            : 'ent-tone-info'
                        }`}
                      >
                        {j.status}
                      </span>
                    </td>
                    <td data-label="Progress">{j.progress_pct}%</td>
                    <td data-label="Updated">{formatShortDate(j.finished_at || j.started_at || j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'audit' && (
          <div className="table-wrapper" tabIndex={0} role="region" aria-label="Security audit trail">
            <table className="ent-table">
              <thead>
                <tr>
                  <th scope="col">Timestamp</th>
                  <th scope="col">Event</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Resource</th>
                </tr>
              </thead>
              <tbody>
                {auditLogs.map((log) => (
                  <tr key={log.id}>
                    <td data-label="Timestamp">{formatShortDate(log.created_at)}</td>
                    <th scope="row">{log.event_type}</th>
                    <td data-label="Outcome">
                      <span
                        className={`ent-status-pill ${
                          log.outcome === 'success'
                            ? 'ent-tone-success'
                            : log.outcome === 'denied' || log.outcome === 'quarantined'
                            ? 'ent-tone-warning'
                            : 'ent-tone-danger'
                        }`}
                      >
                        {log.outcome}
                      </span>
                    </td>
                    <td data-label="Resource">
                      {log.resource_type} {log.resource_id ? `(${log.resource_id.slice(0, 8)})` : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <EnterpriseDialog
        open={userModalOpen}
        title="Create Organization User"
        onClose={() => {
          setNewUserPassword('');
          setUserModalOpen(false);
        }}
        maxWidth="520px"
      >
        <form className="auth-form" onSubmit={handleCreateUser}>
          <div className="auth-field">
            <label htmlFor={newNameId}>Full Name</label>
            <input
              id={newNameId}
              type="text"
              className="ent-input"
              required
              value={newUserFullName}
              onChange={(e) => setNewUserFullName(e.target.value)}
            />
          </div>
          <div className="auth-field">
            <label htmlFor={newEmailId}>Work Email</label>
            <input
              id={newEmailId}
              type="email"
              className="ent-input"
              required
              value={newUserEmail}
              onChange={(e) => setNewUserEmail(e.target.value)}
            />
          </div>
          <div className="auth-field">
            <label htmlFor={newPassId}>Temporary Password (min 12 characters, mixed classes)</label>
            <input
              id={newPassId}
              type="password"
              className="ent-input"
              autoComplete="new-password"
              required
              minLength={12}
              value={newUserPassword}
              onChange={(e) => setNewUserPassword(e.target.value)}
            />
          </div>
          <div className="upload-meta-grid">
            <div className="form-field-compact">
              <label htmlFor={newRoleId}>Role</label>
              <select
                id={newRoleId}
                className="ent-select"
                value={newUserRole}
                onChange={(e) => setNewUserRole(e.target.value)}
              >
                <option value="employee">Employee</option>
                <option value="document_manager">Document Manager</option>
                {isSysAdmin && <option value="department_admin">Department Manager</option>}
                {isSysAdmin && <option value="read_only_auditor">Read-Only Auditor</option>}
                {isSysAdmin && <option value="system_admin">System Administrator</option>}
              </select>
            </div>
            <div className="form-field-compact">
              <label htmlFor={newDeptId}>Department</label>
              <select
                id={newDeptId}
                className="ent-select"
                value={newUserDeptId}
                onChange={(e) => setNewUserDeptId(e.target.value)}
              >
                <option value="">None / Organization</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.code})
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="preview-modal-actions">
            <button type="button" className="dedicated-pill-btn" onClick={() => setUserModalOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="action-capsule-black">
              {loading ? <LoaderCircle size={14} className="spin" aria-hidden="true" /> : <Plus size={14} aria-hidden="true" />}
              <span>Create Account</span>
            </button>
          </div>
        </form>
      </EnterpriseDialog>
    </div>
  );
}
