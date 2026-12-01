import type { ReactNode } from "react";
import AdmIcon from "./AdmIcon";

type Props = { onClose?: () => void };

const details = [
  { label: "المنتج", value: "AdmRail ERP" },
  { label: "الإصدار الرئيسي", value: "الإصدار الثاني · V2" },
  { label: "رقم البناء", value: "0.1.0" },
  { label: "سنة الإصدار", value: "2026" },
];

const principles = [
  {
    title: "الممارسات المحاسبية الدولية",
    text: "مراعاة المبادئ والمعالجات المحاسبية المتوافقة مع المعايير الدولية للتقارير المالية (IFRS)، بحسب نطاق التطبيق وطبيعة النشاط.",
    icon: "01",
  },
  {
    title: "مراعاة المتطلبات المصرية",
    text: "مراعاة طبيعة البيئة المحاسبية والضريبية المصرية والتشريعات ذات الصلة، مع قابلية تهيئة الإعدادات وفق المتطلبات القانونية السارية.",
    icon: "02",
  },
  {
    title: "الدقة والرقابة المالية",
    text: "تنظيم القيود والترحيلات والتسويات والإقفالات، مع توفير أدوات للمراجعة والتتبع وتعزيز سلامة الإجراءات.",
    icon: "03",
  },
  {
    title: "تكامل العمليات",
    text: "ربط الحسابات بالمبيعات والمشتريات والمخزون والخزينة والبنوك لدعم ترابط البيانات المالية والإدارية.",
    icon: "04",
  },
  {
    title: "تقارير تدعم القرار",
    text: "توفير القوائم المالية وميزان المراجعة والتقارير التحليلية لمساعدة الإدارة على قراءة الأداء واتخاذ قرارات مبنية على بيانات واضحة.",
    icon: "05",
  },
  {
    title: "الحماية والمرونة",
    text: "الاهتمام بصلاحيات المستخدمين وحماية البيانات والنسخ الاحتياطي، مع بنية قابلة للتطوير لاستيعاب احتياجات الشركات وفروعها.",
    icon: "06",
  },
];

function InfoCard({ title, children }: { title: string; children: ReactNode }) {
  return <article className="metric-card about-info-card"><div className="metric-top"><span>{title}</span><i className="metric-icon blue">A</i></div>{children}</article>;
}

export default function AboutPanel({ onClose }: Props) {
  return <section className="work-panel about-program-panel" aria-labelledby="about-program-title">
    <div className="work-panel-head">
      <div><p className="eyebrow">ADMRAIL ERP · معلومات المنتج</p><h2 id="about-program-title">عن البرنامج وحقوق الملكية</h2><p>معلومات الإصدار، ورؤية المنتج، والمبادئ التي يستند إليها تصميم النظام.</p></div>
      {onClose && <button type="button" className="subtle-button" onClick={onClose}><AdmIcon name="close" size={16} /> إغلاق</button>}
    </div>

    <div className="metrics-grid about-info-grid">
      {details.map(item => <InfoCard key={item.label} title={item.label}><strong className="metric-value about-info-value">{item.value}</strong></InfoCard>)}
    </div>

    <section className="about-detail-card about-mission-card">
      <span className="about-detail-kicker">منظومة متكاملة للإدارة المالية والمحاسبية</span>
      <h3>إدارة أكثر دقة، ورقابة أقوى، وقرارات أكثر ثقة</h3>
      <p>تم تصميم وتطوير AdmRail ERP ليكون نظامًا متكاملًا لإدارة العمليات المالية والمحاسبية والإدارية، وفقًا لأفضل الممارسات والمفاهيم المحاسبية، مع مراعاة طبيعة بيئة الأعمال ومتطلبات التطبيق في السوق المصري.</p>
    </section>

    <div className="about-principles-grid">
      {principles.map(item => <article className="about-detail-card about-principle-card" key={item.icon}>
        <span className="about-principle-number">{item.icon}</span>
        <h3>{item.title}</h3>
        <p>{item.text}</p>
      </article>)}
    </div>

    <section className="about-detail-card about-vision-card">
      <span className="about-detail-kicker">رؤيتنا</span>
      <h3>تقنية تخدم الإدارة وتدعم نمو الأعمال</h3>
      <p>تقديم منظومة ERP عربية احترافية تجمع بين قوة المعالجة المحاسبية وسهولة الاستخدام ودقة المعلومات، وتساعد المؤسسات على تنظيم أعمالها وتحسين الرقابة ورفع كفاءة الأداء.</p>
    </section>

    <div className="about-ownership-grid">
      <section className="about-detail-card">
        <span className="about-detail-kicker">البرمجة والتصميم</span>
        <h3>إعداد وتطوير</h3>
        <strong>Ahmed elshaer</strong>
      </section>
      <section className="about-detail-card">
        <span className="about-detail-kicker">التقنيات المستخدمة</span>
        <h3>البنية التقنية</h3>
        <strong>Django · React · TypeScript · PostgreSQL</strong>
        <p>تطبيق أعمال داخلي مصمم للعمل عبر الشبكة المحلية للشركة، بواجهة استخدام وخدمات خلفية وقاعدة بيانات مترابطة.</p>
      </section>
    </div>

    <div className="about-copyright">
      <strong>© 2026 Ahmed elshaer — AdmRail ERP. جميع الحقوق محفوظة.</strong>
      <span>معلومات ملكية المنتج مستقلة عن بيانات الشركات المحاسبية التي تتم إدارتها داخل النظام.</span>
      <span>الإشارة إلى المعايير والممارسات المحاسبية توضح مرجعية التصميم، ولا تمثل ادعاءً بالحصول على اعتماد أو شهادة رسمية من جهة محلية أو دولية.</span>
    </div>
  </section>;
}
