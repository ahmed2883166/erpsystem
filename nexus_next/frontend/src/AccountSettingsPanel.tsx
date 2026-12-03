import { useState, type ChangeEvent, type FormEvent } from "react";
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
  const [mfaSetupQr, setMfaSetupQr] = useState("");
  const [mfaSetupSecret, setMfaSetupSecret] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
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

  async function beginMfaEnrollment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const result = await authApi.login(user.username, mfaPassword, true);
      if (!result.mfa_required || !result.enrollment_required || !result.qr_data_uri || !result.secret) {
        throw new Error("تعذر بدء إعداد المصادقة الثنائية لهذا الحساب.");
      }
      setMfaSetupQr(result.qr_data_uri); setMfaSetupSecret(result.secret); setMfaToken("");
      setNotice("امسح رمز QR بتطبيق المصادقة، ثم أدخل الرمز المكوّن من 6 أرقام لإكمال التفعيل.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر بدء المصادقة الثنائية."); }
    finally { setBusy(false); }
  }

  async function completeMfaEnrollment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const result = await authApi.verifyMfa(mfaToken.trim());
      if (!result.authenticated) throw new Error("لم يكتمل تفعيل المصادقة الثنائية.");
      const refreshed = await authApi.current();
      if (refreshed.user) onUserUpdated(refreshed.user);
      setMfaPassword(""); setMfaToken(""); setMfaSetupQr(""); setMfaSetupSecret("");
      setRecoveryCodes(result.recovery_codes || []);
      setNotice("تم تفعيل المصادقة الثنائية بنجاح. احتفظ بأكواد الاسترداد في مكان آمن.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر إكمال تفعيل المصادقة الثنائية."); }
    finally { setBusy(false); }
  }

  async function changeTheme(event: ChangeEvent<HTMLSelectElement>) {
    const theme = event.target.value as SessionUser["theme_preference"];
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await authApi.updateThemePreference(theme);
      onUserUpdated({ ...user, theme_preference: result.theme_preference });
      setNotice("تم حفظ مظهر حسابك الشخصي.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر حفظ المظهر."); }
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
        <label className="form-wide">مظهر النظام<select value={user.theme_preference} onChange={changeTheme} disabled={busy}><option value="light">فاتح</option><option value="dark">داكن</option><option value="system">حسب إعداد الجهاز</option></select></label>
        <label>اسم المستخدم<input value={user.username} readOnly disabled /></label>
        <label>الاسم الظاهر<input value={displayName} maxLength={160} onChange={e=>setDisplayName(e.target.value)} required /></label>
        <label className="form-wide">البريد الإلكتروني<input type="email" value={email} maxLength={254} onChange={e=>setEmail(e.target.value)} /></label>
        <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy}>حفظ بياناتي</button></div>
      </form>
      <form className="journal-form" onSubmit={changePassword}>
        <h3 className="form-wide">تغيير كلمة المرور</h3>
        <label className="form-wide">كلمة المرور الحالية<input type="password" autoComplete="current-password" value={currentPassword} onChange={e=>setCurrentPassword(e.target.value)} required /></label>
        <label>كلمة المرور الجديدة<input type="password" autoComplete="new-password" minLength={12} value={newPassword} onChange={e=>setNewPassword(e.target.value)} required /></label>
        <label>تأكيد كلمة المرور<input type="password" autoComplete="new-password" minLength={10} value={confirmPassword} onChange={e=>setConfirmPassword(e.target.value)} required /></label>
        <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy}>تغيير كلمة المرور</button></div>
      </form>
      <section className="journal-form">
        <h3 className="form-wide">المصادقة الثنائية</h3>
        <p className="form-wide">{user.totp_enabled ? "المصادقة الثنائية مفعّلة على حسابك." : "يمكنك تفعيل المصادقة الثنائية باستخدام تطبيق مصادقة يدعم TOTP."}</p>
        {!user.totp_enabled && !mfaSetupQr && <form className="form-grid" onSubmit={beginMfaEnrollment}>
          <label className="form-wide">كلمة المرور الحالية<input type="password" autoComplete="current-password" value={mfaPassword} onChange={e=>setMfaPassword(e.target.value)} required /></label>
          <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy}>بدء تفعيل المصادقة الثنائية</button></div>
        </form>}
        {!user.totp_enabled && mfaSetupQr && <form className="form-grid" onSubmit={completeMfaEnrollment}>
          <div className="form-wide"><img src={mfaSetupQr} alt="رمز QR لإعداد المصادقة الثنائية" style={{width:180,height:180}} /></div>
          <p className="form-wide">إذا تعذر مسح الرمز، أدخل المفتاح يدويًا في تطبيق المصادقة:</p>
          <code className="form-wide">{mfaSetupSecret}</code>
          <label className="form-wide">رمز التحقق من التطبيق<input inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={mfaToken} onChange={e=>setMfaToken(e.target.value.replace(/\D/g,""))} required /></label>
          <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy || mfaToken.length !== 6}>تأكيد وتفعيل المصادقة</button></div>
        </form>}
        {user.totp_enabled && <form className="form-grid" onSubmit={disableMfa}>
          <label>كلمة المرور الحالية<input type="password" autoComplete="current-password" value={mfaPassword} onChange={e=>setMfaPassword(e.target.value)} required /></label>
          <label>رمز تطبيق المصادقة<input inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={mfaToken} onChange={e=>setMfaToken(e.target.value.replace(/\D/g,""))} required /></label>
          <div className="form-actions form-wide"><button className="subtle-button" type="submit" disabled={busy}>إيقاف المصادقة الثنائية</button></div>
        </form>}
        {recoveryCodes.length > 0 && <div className="form-wide"><strong>أكواد الاسترداد — تظهر مرة واحدة فقط</strong><ul>{recoveryCodes.map(code=><li key={code}><code>{code}</code></li>)}</ul></div>}
      </section>
    </div>
  </section>;
}
