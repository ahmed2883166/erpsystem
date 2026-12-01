/*
 * شاشة دخول Admrail ERP v2: MFA إلزامية للأدوار الحساسة واختيارية لبقية المستخدمين.
 */
import { useState, type FormEvent } from "react";
import { authApi } from "./api";

type Props = { onLogin: () => void };

export default function LoginPanel({ onLogin }: Props) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [enableMfa, setEnableMfa] = useState(false);
  const [token, setToken] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [mfaStep, setMfaStep] = useState(false);
  const [enrollment, setEnrollment] = useState(false);
  const [secret, setSecret] = useState("");
  const [qrDataUri, setQrDataUri] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [savedRecoveryCodes, setSavedRecoveryCodes] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const finishLogin = () => {
    setPassword("");
    setToken("");
    setRecoveryCode("");
    onLogin();
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (!mfaStep) {
        const result = await authApi.login(username.trim(), password, enableMfa);
        if (result.mfa_required) {
          setMfaStep(true);
          setEnrollment(Boolean(result.enrollment_required));
          setSecret(result.secret || "");
          setQrDataUri(result.qr_data_uri || "");
          setPassword("");
          return;
        }
        if (!result.authenticated) throw new Error("تعذر إنشاء جلسة الدخول.");
      } else {
        const result = await authApi.verifyMfa(
          useRecovery ? "" : token.trim(),
          useRecovery ? recoveryCode.trim() : "",
        );
        if (!result.authenticated) throw new Error("تعذر إكمال التحقق بخطوتين.");
        if (result.recovery_codes?.length) {
          setRecoveryCodes(result.recovery_codes);
          return;
        }
      }
      finishLogin();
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
    setQrDataUri("");
    setToken("");
    setRecoveryCode("");
    setUseRecovery(false);
    setEnableMfa(false);
    setError("");
  };

  const copyRecoveryCodes = async () => {
    try {
      await navigator.clipboard.writeText(recoveryCodes.join("\n"));
      setSavedRecoveryCodes(true);
      setError("");
    } catch {
      setError("تعذر النسخ تلقائيًا؛ حدّد الأكواد وانسخها يدويًا.");
    }
  };

  if (recoveryCodes.length > 0) {
    return (
      <main className="auth-screen" dir="rtl">
        <section className="auth-card">
          <div className="auth-brand-mark">N</div>
          <p className="auth-eyebrow">Admrail ERP v2</p>
          <h1>أكواد الاسترداد الاحتياطية</h1>
          <p className="auth-description">
            تم تفعيل التحقق بخطوتين. كل كود يُستخدم مرة واحدة فقط عند فقد الهاتف أو تعذر تطبيق المصادقة.
          </p>
          <div className="auth-description" role="alert">
            <strong>احفظ الأكواد الآن — لن تظهر مرة أخرى.</strong>
            <div dir="ltr" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginTop: 12 }}>
              {recoveryCodes.map((code) => <code key={code}>{code}</code>)}
            </div>
          </div>
          <button className="auth-submit" type="button" onClick={copyRecoveryCodes}>
            نسخ الأكواد
          </button>
          <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <input type="checkbox" checked={savedRecoveryCodes}
              onChange={(event) => setSavedRecoveryCodes(event.target.checked)} />
            حفظت الأكواد في مكان آمن
          </label>
          <button className="primary-button auth-submit" type="button"
            disabled={!savedRecoveryCodes} onClick={finishLogin}>
            متابعة إلى النظام
          </button>
          {error && <div className="error-banner" role="alert">{error}</div>}
        </section>
      </main>
    );
  }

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
            <label style={{ display: "flex", gap: 10, alignItems: "flex-start", marginTop: 8 }}>
              <input type="checkbox" checked={enableMfa}
                onChange={(event) => setEnableMfa(event.target.checked)} disabled={busy}
                style={{ width: 18, height: 18, marginTop: 3 }} />
              <span>
                تفعيل المصادقة الثنائية لهذا الحساب (اختياري للأدوار الأخرى)
                <small style={{ display: "block", opacity: 0.75, marginTop: 4 }}>
                  مدير الشركة والمحاسب ومديرو الموارد البشرية والمشتريات والمبيعات والمخازن مطالبون بها تلقائيًا، حتى دون تحديد هذا الخيار.
                </small>
              </span>
            </label>
          </>
        ) : (
          <>
            {enrollment ? (
              <>
                <p className="auth-description">
                  امسح رمز QR بتطبيق المصادقة، أو أدخل المفتاح يدويًا إذا كان الهاتف بلا كاميرا. لا يحتاج الإعداد إلى إنترنت.
                </p>
                {qrDataUri && (
                  <div style={{ textAlign: "center", padding: 12 }}>
                    <img src={qrDataUri} alt="رمز QR لإعداد المصادقة" width="190" height="190" />
                  </div>
                )}
                <div className="auth-description" role="note">
                  <strong>مفتاح الإعداد اليدوي:</strong>
                  <code dir="ltr" style={{ display: "block", overflowWrap: "anywhere", marginTop: 8 }}>{secret}</code>
                  <small>في Google Authenticator اختر إضافة رمز ثم إدخال مفتاح إعداد. لا تشارك هذا المفتاح.</small>
                </div>
              </>
            ) : (
              <p className="auth-description">
                {useRecovery
                  ? "أدخل كود استرداد احتياطيًا لم تستخدمه من قبل."
                  : "أدخل رمز التحقق المكوّن من 6 أرقام من تطبيق المصادقة."}
              </p>
            )}
            {useRecovery ? (
              <label>
                كود الاسترداد
                <input dir="ltr" autoComplete="off" required value={recoveryCode}
                  onChange={(event) => setRecoveryCode(event.target.value.toUpperCase().replace(/[^A-F0-9]/g, ""))}
                  maxLength={20} disabled={busy} />
              </label>
            ) : (
              <label>
                رمز التحقق
                <input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}"
                  maxLength={6} required value={token}
                  onChange={(event) => setToken(event.target.value.replace(/\D/g, ""))} disabled={busy} />
              </label>
            )}
            {!enrollment && (
              <button type="button" className="auth-submit" onClick={() => {
                setUseRecovery((value) => !value);
                setToken("");
                setRecoveryCode("");
                setError("");
              }} disabled={busy}>
                {useRecovery ? "استخدام تطبيق المصادقة" : "استخدام كود استرداد بدل الهاتف"}
              </button>
            )}
          </>
        )}
        {error && <div className="error-banner" role="alert">{error}</div>}
        <button className="primary-button auth-submit" type="submit"
          disabled={busy || (!mfaStep && (!username || !password)) ||
            (mfaStep && (useRecovery ? recoveryCode.length !== 20 : token.length !== 6))}>
          {busy ? "جارٍ التحقق…" : mfaStep ? "تأكيد الرمز والدخول" : "دخول إلى النظام"}
        </button>
        {mfaStep && <button type="button" className="auth-submit" onClick={cancelMfa} disabled={busy}>إلغاء</button>}
      </form>
    </main>
  );
}
