/*
 * شاشة دخول Admrail ERP v2: كلمة المرور ثم رمز TOTP للحسابات المحمية.
 */
import { useState, type FormEvent } from "react";
import { authApi } from "./api";

type Props = { onLogin: () => void };

export default function LoginPanel({ onLogin }: Props) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState("");
  const [mfaStep, setMfaStep] = useState(false);
  const [enrollment, setEnrollment] = useState(false);
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (!mfaStep) {
        const result = await authApi.login(username.trim(), password);
        if (result.mfa_required) {
          setMfaStep(true);
          setEnrollment(Boolean(result.enrollment_required));
          setSecret(result.secret || "");
          setPassword("");
          return;
        }
        if (!result.authenticated) throw new Error("تعذر إنشاء جلسة الدخول.");
      } else {
        const result = await authApi.verifyMfa(token.trim());
        if (!result.authenticated) throw new Error("تعذر إكمال التحقق بخطوتين.");
      }
      setPassword("");
      setToken("");
      onLogin();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تسجيل الدخول.");
    } finally {
      setBusy(false);
    }
  };

  const cancelMfa = () => {
    setMfaStep(false);
    setEnrollment(false);
    setSecret("");
    setToken("");
    setError("");
  };

  return (
    <main className="auth-screen" dir="rtl">
      <form className="auth-card" onSubmit={submit}>
        <div className="auth-brand-mark">N</div>
        <p className="auth-eyebrow">Admrail ERP v2</p>
        <h1>{mfaStep ? "التحقق بخطوتين" : "تسجيل الدخول"}</h1>
        {!mfaStep ? (
          <>
            <p className="auth-description">أدخل بيانات حسابك للوصول إلى نظام إدارة الشركة.</p>
            <label>
              اسم المستخدم
              <input autoComplete="username" required value={username}
                onChange={(event) => setUsername(event.target.value)} disabled={busy} />
            </label>
            <label>
              كلمة المرور
              <input type="password" autoComplete="current-password" required value={password}
                onChange={(event) => setPassword(event.target.value)} disabled={busy} />
            </label>
          </>
        ) : (
          <>
            <p className="auth-description">
              {enrollment
                ? "أضف المفتاح التالي يدويًا في تطبيق مصادقة يدعم TOTP، ثم أدخل الرمز المكوّن من 6 أرقام."
                : "أدخل رمز التحقق المكوّن من 6 أرقام من تطبيق المصادقة."}
            </p>
            {enrollment && (
              <div className="auth-description" role="note">
                <strong>مفتاح الإعداد السري:</strong>
                <code dir="ltr" style={{ display: "block", overflowWrap: "anywhere", marginTop: 8 }}>{secret}</code>
                <small>احتفظ بالمفتاح في مكان آمن ولا تشاركه مع أي شخص.</small>
              </div>
            )}
            <label>
              رمز التحقق
              <input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}"
                maxLength={6} required value={token}
                onChange={(event) => setToken(event.target.value.replace(/\D/g, ""))} disabled={busy} />
            </label>
          </>
        )}
        {error && <div className="error-banner" role="alert">{error}</div>}
        <button className="primary-button auth-submit" type="submit"
          disabled={busy || (!mfaStep && (!username || !password)) || (mfaStep && token.length !== 6)}>
          {busy ? "جارٍ التحقق…" : mfaStep ? "تأكيد الرمز والدخول" : "دخول إلى النظام"}
        </button>
        {mfaStep && <button type="button" className="auth-submit" onClick={cancelMfa} disabled={busy}>إلغاء</button>}
      </form>
    </main>
  );
}
