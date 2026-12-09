import { ValidatedForm } from "./ValidatedForm";
import { PaginationBar, usePagedRows } from "./PaginationBar";
import React, { useEffect, useRef, useState } from "react";
import { AccessPanel } from "./AccessPanel";
import { CollegeSelect } from "./CollegeSelect";
import { request, type AccountPreset, type Role, type Session, type User } from "./api";
import { roleNames } from "./navigation";

export function AccountManagementPanel({
  session,
  admin,
  onError,
  onNotice,
  onSelfReset,
}: {
  session: Session;
  admin: boolean;
  onError: (message: string) => void;
  onNotice: (message: string) => void;
  onSelfReset: () => void;
}) {
  const [users, setUsers] = useState<User[]>([]);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [preset, setPreset] = useState<AccountPreset>("ordinary");
  const [accountCollege, setAccountCollege] = useState("");
  const [accountScope, setAccountScope] = useState<"college" | "school">("college");
  const [editingAccount, setEditingAccount] = useState<User | null>(null);
  const [busy, setBusy] = useState(false);
  const accountFormRef = useRef<HTMLElement>(null);

  const [roleTab, setRoleTab] = useState("全部");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("全部");
  function matchesRole(user: User, tab: string) {
    if (tab === "导师") return user.roles.includes("mentor");
    if (tab === "学生") return user.roles.includes("student");
    if (tab === "管理员") return user.roles.some(role => role.endsWith("_admin"));
    return true;
  }
  const accounts = usePagedRows(users.filter(user =>
    matchesRole(user, roleTab) && user.username.toLowerCase().includes(search.trim().toLowerCase()) &&
    (status === "全部" || user.active === (status === "正常"))
  ).sort((a, b) => b.id - a.id));

  async function refresh() {
    try {
      setUsers(await request<User[]>("/api/users"));
    } catch (e) {
      onError((e as Error).message);
    }
  }

  useEffect(() => {
    if (admin) void refresh();
  }, [admin]);

  async function perform(action: () => Promise<void>) {
    if (busy) return;
    onError("");
    onNotice("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function create(event: React.FormEvent) {
    event.preventDefault();
    await perform(async () => {
      const account = editingAccount;
      await request(
        account ? `/api/users/${account.id}` : "/api/users",
        account ? "PATCH" : "POST",
        {
          ...(account
            ? { active: account.active, expected_version: account.version }
            : { username, password }),
          roles: [preset === "full" ? "platform_admin" : "college_analyst"],
          preset,
          scope: accountScope,
          college: accountScope === "college" ? accountCollege.trim() : "",
          request_id: crypto.randomUUID(),
        },
        session.csrf_token,
      );
      if (!account) {
        setRoleTab("全部");
        setSearch("");
        setStatus("全部");
        accounts.bar.onPage(1);
      }
      setUsername("");
      setPassword("");
      setEditingAccount(null);
      setPreset("ordinary");
      setAccountScope("college");
      setAccountCollege("");
      onNotice(account ? "账号权限已更新" : "账号已创建，权限已自动配置");
      await refresh();
    });
  }

  async function update(user: User, nextRoles: Role[], active: boolean) {
    await perform(async () => {
      await request(
        `/api/users/${user.id}`,
        "PATCH",
        {
          roles: nextRoles,
          active,
          expected_version: user.version,
          request_id: crypto.randomUUID(),
        },
        session.csrf_token,
      );
      onNotice("账号已更新，受影响账号需重新登录");
      await refresh();
    });
  }

  return (
    <>
      <section className="card" ref={accountFormRef}>
        <h2>{editingAccount ? `更改权限 · ${editingAccount.username}` : "创建个人账号"}</h2>
        <ValidatedForm className="account-form" onSubmit={create}>
          {!editingAccount && (
            <>
              <label>
                新账号用户名
                <input
                  value={username}
                  autoComplete="off"
                  pattern={"[A-Za-z0-9_.\\-]{3,64}"}
                  title="3～64位字母、数字、点、下划线或短横线"
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </label>
              <label>
                初始密码
                <input
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  minLength={12}
                  maxLength={128}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </label>
            </>
          )}
          <label>
            账号权限
            <select
              value={preset}
              onChange={(e) => setPreset(e.target.value === "full" ? "full" : "ordinary")}
            >
              <option value="ordinary">普通</option>
              <option value="full">全权限</option>
            </select>
          </label>
          <label>
            操作范围
            <select
              value={accountScope}
              onChange={(event) =>
                setAccountScope(event.target.value === "school" ? "school" : "college")
              }
            >
              <option value="college">指定学院</option>
              <option value="school">全校</option>
            </select>
          </label>
          {accountScope === "college" && (
            <CollegeSelect
              key={editingAccount?.id ?? "new"}
              label="所属学院"
              value={accountCollege}
              onChange={setAccountCollege}
              required
            />
          )}
          <p className="muted">
            新权限：{preset === "ordinary" ? "普通" : "全权限"} ·{" "}
            {accountScope === "school" ? "全校" : accountCollege || "请选择学院"}。
            {preset === "ordinary"
              ? "可查看和分析，学生姓名和学号会隐藏。"
              : "可管理账号，查看、导入、修改和导出数据，也可查看学生身份与下载原件。"}
          </p>
          {editingAccount && (
            <p className="muted">
              原权限：
              {editingAccount.account_preset === "full"
                ? "全权限"
                : editingAccount.account_preset === "ordinary"
                  ? "普通"
                  : "原有配置"}
              {editingAccount.account_scope === "school"
                ? " · 全校"
                : ` · ${editingAccount.account_colleges?.join("、") || "未配置学院业务权限"}`}
              {editingAccount.school_view && editingAccount.account_scope !== "school" && " · 全校查看"}
              。保存将替换原有权限。
            </p>
          )}
          <button disabled={busy}>
            {editingAccount ? "保存权限" : "创建账号"}
          </button>
          {editingAccount && (
            <button className="secondary" type="button" onClick={() => setEditingAccount(null)}>
              取消
            </button>
          )}
        </ValidatedForm>
      </section>
      <section className="card">
        <h2>
          账号列表 <span className="muted">{users.length}</span>
        </h2>
        <div className="account-filters">
          <div className="account-role-tabs" role="group" aria-label="账号角色">
            {["全部", "管理员", "导师", "学生"].map(tab => <button type="button" key={tab}
              className="secondary" aria-pressed={roleTab === tab}
              onClick={() => { setRoleTab(tab); accounts.bar.onPage(1); }}>
              {tab}（{users.filter(user => matchesRole(user, tab)).length}）
            </button>)}
          </div>
          <label>搜索用户名<input type="search" value={search} onChange={e => { setSearch(e.target.value); accounts.bar.onPage(1); }} /></label>
          <label>账号状态<select value={status} onChange={e => { setStatus(e.target.value); accounts.bar.onPage(1); }}>
            {["全部", "正常", "已停用"].map(value => <option key={value}>{value}</option>)}
          </select></label>
        </div>
        <div className="table-wrap">
          <table className="accounts-table">
            <thead>
              <tr>
                <th>用户名</th>
                <th>账号权限</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {accounts.rows.map((user) => (
                <tr key={user.id}>
                  <td>
                    <strong>{user.username}</strong>
                    {user.id === session.user.id && <small>当前账号</small>}
                  </td>
                  <td>
                    {user.account_preset ? (
                      <>
                        <span>{user.account_preset === "full" ? "全权限" : "普通"}</span>
                        <small>
                          {user.account_scope === "school" ? "全校" : user.preset_college}
                        </small>
                      </>
                    ) : (
                      <>
                        原有配置
                        <small>{user.roles.map((role) => roleNames[role]).join("、")}</small>
                      </>
                    )}
                  </td>
                  <td>
                    <span className={user.active ? "badge" : "badge disabled"}>
                      {user.active ? "正常" : "已停用"}
                    </span>
                  </td>
                  <td><div className="account-actions">
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => {
                        setEditingAccount(user);
                        setPreset(user.roles.includes("platform_admin") ? "full" : "ordinary");
                        setAccountCollege(user.preset_college ?? "");
                        setAccountScope(user.account_scope === "school" ? "school" : "college");
                        accountFormRef.current?.scrollIntoView({ block: "start" });
                      }}
                    >
                      更改权限
                    </button>{" "}
                    <details>
                      <summary>重置密码</summary>
                      <ValidatedForm
                        onSubmit={(event) => {
                          event.preventDefault();
                          const form = event.currentTarget;
                          const nextPassword = String(new FormData(form).get("password") ?? "");
                          void perform(async () => {
                            await request(
                              `/api/users/${user.id}/reset-password`,
                              "POST",
                              nextPassword ? { password: nextPassword } : {},
                              session.csrf_token,
                            );
                            form.reset();
                            if (user.id === session.user.id) onSelfReset();
                            onNotice("密码已重置，账号需重新登录并改密");
                          });
                        }}
                      >
                        <label>
                          指定密码（留空恢复学号或工号后 6 位）
                          <input
                            type="password"
                            name="password"
                            autoComplete="new-password"
                            minLength={12}
                            maxLength={128}
                          />
                        </label>
                        <button disabled={busy}>确认重置</button>
                      </ValidatedForm>
                    </details>
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => {
                        if (
                          user.active &&
                          !window.confirm(
                            `确认停用账号 ${user.username}？停用后该账号将无法登录。`,
                          )
                        ) {
                          return;
                        }
                        void update(user, user.roles, !user.active);
                      }}
                    >
                      {user.active ? "停用" : "启用"}
                    </button>
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {accounts.bar.total === 0 && <p>没有匹配的账号。</p>}
        <PaginationBar label="账号列表" {...accounts.bar} />
      </section>
      <details className="card">
        <summary>高级授权</summary>
        <AccessPanel
          key={session.user.id}
          admin={admin}
          csrf={session.csrf_token}
          users={users}
          fetcher={request}
        />
      </details>
    </>
  );
}
