import { ValidatedForm } from "./ValidatedForm";
import React, { useState } from "react";
import { request } from "./api";

export function LoginIntro() {
  return (
    <section className="intro">
      <div className="login-identity">
        <img src="/tongji-emblem.png" width="56" height="56" alt="同济大学校标" />
        <span>AQP-PGS</span>
      </div>
      <div className="login-story">
        <h1>
          研究生培养
          <br />
          质量研究平台
        </h1>
        <p>从研究院总体画像，下钻至学生培养记录与评价依据。</p>
      </div>
      <div className="login-scene-footer">
        <a
          className="login-photo-credit"
          href="https://gsu.tongji.edu.cn/info/1060/1241.htm"
          target="_blank"
          rel="noreferrer"
        >
          同济大学图书馆 · 校园影像
        </a>
      </div>
    </section>
  );
}

export function ForcedPasswordChange({
  csrf,
  onDone,
}: {
  csrf: string;
  onDone: () => void;
}) {
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    if (newPassword !== confirm) {
      setError("两次输入的新密码不一致");
      return;
    }
    if (newPassword.length < 12 || newPassword.length > 128) {
      setError("新密码长度须为 12～128 个字符");
      return;
    }
    setBusy(true);
    try {
      await request(
        "/api/change-password",
        "POST",
        { old_password: oldPassword, new_password: newPassword },
        csrf,
      );
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <ValidatedForm onSubmit={submit}>
        <label>
          当前密码（初始密码）
          <input
            type="password"
            autoComplete="current-password"
            value={oldPassword}
            onChange={(e) => setOldPassword(e.target.value)}
            required
            maxLength={128}
          />
        </label>
        <label>
          新密码
          <input
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        <label>
          确认新密码
          <input
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        <button disabled={busy}>{busy ? "正在修改…" : "修改密码并进入平台"}</button>
      </ValidatedForm>
      <p className="muted small">新密码长度须为 12～128 个字符；修改后请妥善保管。</p>
    </>
  );
}

export function LoginScreen({
  username,
  password,
  busy,
  alert,
  onUsernameChange,
  onPasswordChange,
  onSubmit,
}: {
  username: string;
  password: string;
  busy: boolean;
  alert: React.ReactNode;
  onUsernameChange: (value: string) => void;
  onPasswordChange: (value: string) => void;
  onSubmit: (event: React.FormEvent) => void;
}) {
  return (
    <main className="login-shell">
      <LoginIntro />
      <section className="login-access">
        <div className="login-form">
          <h2>登录工作平台</h2>
          <p className="muted">学生使用学号、导师使用工号登录；平台管理账号使用管理员账号登录。</p>
          {alert}
          <ValidatedForm onSubmit={onSubmit}>
            <label>
              学号 / 工号 / 管理员账号
              <input
                autoComplete="username"
                pattern={"[A-Za-z0-9_.\\-]{3,64}"}
                title="账号须为 3～64 个字母、数字、点、下划线或短横线"
                value={username}
                onChange={(e) => onUsernameChange(e.target.value)}
                required
                minLength={3}
                maxLength={64}
              />
            </label>
            <label>
              密码
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => onPasswordChange(e.target.value)}
                required
                maxLength={128}
              />
            </label>
            <button disabled={busy}>{busy ? "正在登录…" : "登录平台"}</button>
          </ValidatedForm>
          <p className="muted small">账号遇到问题？请联系平台维护人员。</p>
        </div>
      </section>
    </main>
  );
}
