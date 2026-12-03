import { useState, type FormEvent } from "react";
import { authApi, type SessionUser } from "./api";

// Self-service controls are scoped to the authenticated account; the API enforces ownership.

export default function AccountSettingsPanel({ user, onUserUpdated }: {
  user: SessionUser;
  onUserUpdated: (user: SessionUser) => void;
}) {
  const [displayName, setDisplayName] = useState(user.display_name || "");
  const [email, setEmail] = useState(user.email || "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [mfaPassword, setMfaPassword] = useState("");
  const [mfaToken, setMfaToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const result = await authApi.updateProfile({ display_name: displayName.trim(), email: email.trim() });
      onUserUpdated(result.user); setNotice("تم حفظ بيانات حسابك الشخصية.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر حفظ البيانات."); }
    finally { setBusy(false); }
  }

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    if (newPassword !== confirmPassword) { setBusy(false); setError("كلمتا المرور الجديدتان غير متطابقتين."); return; }
    try {
      await authApi.changePassword(currentPassword, newPassword);
      setCurrentPassword(""); setNewPassword(""); setConfirmPassword("");
      setNotice("تم تغيير كلمة المرور بنجاح.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تغيير كلمة المرور."); }
    finally { setBusy(false); }
  }

  async function disableMfa(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!window.confirm("هل تريد إيقاف المصادقة الثنائية لهذا الحساب؟")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await authApi.disableMfa(mfaPassword, mfaToken);
      setMfaPassword(""); setMfaToken("");
      const refreshed = await authApi.current();
      if (refreshed.user) onUserUpdated(refreshed.user);
      setNotice("تم إيقاف المصادقة الثنائية لهذا الحساب.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر إيقاف المصادقة الثنائية."); }
    finally { setBusy(false); }
  }

  return <section className="work-panel account-settings-panel">
    <div className="work-panel-head"><div><h2>حسابي وبياناتي الشخصية</h2><p>إدارة بيانات حساب الدخول الخاص بك فقط، دون الوصول إلى بيانات حسابات الزملاء.</p></div></div>
    {error && <div className="error-banner" role="alert">{error}</div>}
    {notice && <div className="success-banner" role="status">{notice}</div>}
    <div className="account-settings-grid">
      <form className="journal-form" onSubmit={saveProfile}>
        <h3 className="form-wide">البيانات الشخصية</h3>
        <label>اسم المستخدم<input value={user.username} readOnly disabled /></label>
        <label>الاسم الظاهر<input value={displayName} maxLength={160} onChange={e=>setDisplayName(e.target.value)} required /></label>
        <label className="form-wide">البريد الإلكتروني<input type="email" value={email} maxLength={254} onChange={e=>setEmail(e.target.value)} /></label>
        <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy}>حفظ بياناتي</button></div>
      </form>
      <form className="journal-form" onSubmit={changePassword}>
        <h3 className="form-wide">تغيير كلمة المرور</h3>
        <label className="form-wide">كلمة المرور الحالية<input type="password" autoComplete="current-password" value={currentPassword} onChange={e=>setCurrentPassword(e.target.value)} required /></label>
        <label>كلمة المرور الجديدة<input type="password" autoComplete="new-password" minLength={10} value={newPassword} onChange={e=>setNewPassword(e.target.value)} required /></label>
        <label>تأكيد كلمة المرور<input type="password" autoComplete="new-password" minLength={10} value={confirmPassword} onChange={e=>setConfirmPassword(e.target.value)} required /></label>
        <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy}>تغيير كلمة المرور</button></div>
      </form>
      <form className="journal-form" onSubmit={disableMfa}>
        <h3 className="form-wide">المصادقة الثنائية</h3>
        <p className="form-wide">{user.totp_enabled ? "المصادقة الثنائية مفعّلة على حسابك. إيقافها يتطلب كلمة المرور الحالية ورمزًا صحيحًا من تطبيق المصادقة، وقد تمنع سياسة الدور إيقافها." : "المصادقة الثنائية غير مفعّلة على حسابك."}</p>
        <label>كلمة المرور الحالية<input type="password" autoComplete="current-password" value={mfaPassword} onChange={e=>setMfaPassword(e.target.value)} required disabled={!user.totp_enabled} /></label>
        <label>رمز تطبيق المصادقة<input inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={mfaToken} onChange={e=>setMfaToken(e.target.value.replace(/\D/g,""))} required disabled={!user.totp_enabled} /></label>
        <div className="form-actions form-wide"><button className="subtle-button" type="submit" disabled={busy || !user.totp_enabled}>إيقاف المصادقة الثنائية</button></div>
      </form>
    </div>
  </section>;
}
