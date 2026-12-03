import { useEffect, useMemo, useRef, useState, type RefObject } from "react";

export type SearchableOption = { value: string; label: string; description?: string };
function normalizeSearch(value: string) {
  return value.toLocaleLowerCase("ar").normalize("NFD").replace(/[\u064B-\u065F\u0670\u0640]/g, "").replace(/[أإآٱ]/g, "ا").trim();
}
function useDismiss(open: boolean, close: () => void, root: RefObject<HTMLDivElement | null>) {
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => { if (event.target instanceof Node && !root.current?.contains(event.target)) close(); };
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => { document.removeEventListener("pointerdown", onPointerDown); document.removeEventListener("keydown", onKeyDown); };
  }, [open, close, root]);
}
type SingleProps = { options: SearchableOption[]; value: string; onChange: (value: string) => void; placeholder?: string; required?: boolean; disabled?: boolean; ariaLabel?: string };
export function SearchableSelect({ options, value, onChange, placeholder = "اختر", required = false, disabled = false, ariaLabel }: SingleProps) {
  const [open, setOpen] = useState(false), [query, setQuery] = useState(""), [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null), searchRef = useRef<HTMLInputElement>(null), triggerRef = useRef<HTMLButtonElement>(null);
  const selected = options.find(option => option.value === value);
  const filtered = useMemo(() => { const term = normalizeSearch(query); return term ? options.filter(option => normalizeSearch(option.label + " " + (option.description || "")).includes(term)) : options; }, [options, query]);
  const close = () => { setOpen(false); setQuery(""); };
  useDismiss(open, close, root);
  useEffect(() => { if (open) { setActive(0); searchRef.current?.focus(); } }, [open]);
  const choose = (option: SearchableOption) => { onChange(option.value); close(); triggerRef.current?.focus(); };
  return <div className="adm-search-picker" ref={root}>
    <button ref={triggerRef} type="button" className="adm-search-picker-trigger" role="combobox" aria-label={ariaLabel || placeholder} aria-expanded={open} aria-haspopup="listbox" aria-required={required} disabled={disabled} onClick={() => setOpen(current => !current)}>
      <span className={selected ? "adm-search-picker-value" : "adm-search-picker-placeholder"}>{selected ? <><strong>{selected.label}</strong>{selected.description && <small>{selected.description}</small>}</> : placeholder}</span><span className="adm-search-picker-chevron" aria-hidden="true">⌄</span>
    </button>
    {required && <span className="adm-picker-required" aria-hidden="true">*</span>}
    {open && <div className="adm-search-picker-popover" dir="rtl">
      <div className="adm-search-picker-search"><span aria-hidden="true">⌕</span><input ref={searchRef} type="search" value={query} placeholder="ابحث بالاسم أو الكود..." aria-label="ابحث داخل القائمة" onChange={event => { setQuery(event.target.value); setActive(0); }} onKeyDown={event => {
        if (event.key === "ArrowDown") { event.preventDefault(); setActive(index => Math.min(index + 1, filtered.length - 1)); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setActive(index => Math.max(index - 1, 0)); }
        else if (event.key === "Enter" && filtered[active]) { event.preventDefault(); choose(filtered[active]); }
        else if (event.key === "Escape") { event.preventDefault(); close(); triggerRef.current?.focus(); }
      }} /></div>
      <div className="adm-search-picker-options" role="listbox" aria-label={ariaLabel || placeholder}>
        {filtered.length ? filtered.map((option, index) => <button type="button" role="option" aria-selected={option.value === value} className={"adm-search-picker-option" + (index === active ? " is-active" : "") + (option.value === value ? " is-selected" : "")} key={option.value} onMouseEnter={() => setActive(index)} onClick={() => choose(option)}>
          <span className="adm-search-picker-option-copy"><strong>{option.label}</strong>{option.description && <small>{option.description}</small>}</span>{option.value === value && <span className="adm-search-picker-check" aria-hidden="true">✓</span>}
        </button>) : <div className="adm-search-picker-empty">لا توجد نتائج مطابقة</div>}
      </div><div className="adm-search-picker-footer">{filtered.length} نتيجة</div>
    </div>}
  </div>;
}
type MultiProps = { options: SearchableOption[]; values: string[]; onChange: (values: string[]) => void; placeholder?: string; required?: boolean; disabled?: boolean };
export function SearchableMultiSelect({ options, values, onChange, placeholder = "اختر الموظفين", required = false, disabled = false }: MultiProps) {
  const [open, setOpen] = useState(false), [query, setQuery] = useState(""), [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null), searchRef = useRef<HTMLInputElement>(null), triggerRef = useRef<HTMLButtonElement>(null);
  const selectedOptions = options.filter(option => values.includes(option.value));
  const filtered = useMemo(() => { const term = normalizeSearch(query); return term ? options.filter(option => normalizeSearch(option.label + " " + (option.description || "")).includes(term)) : options; }, [options, query]);
  const close = () => { setOpen(false); setQuery(""); };
  useDismiss(open, close, root);
  useEffect(() => { if (open) { setActive(0); searchRef.current?.focus(); } }, [open]);
  const toggle = (option: SearchableOption) => onChange(values.includes(option.value) ? values.filter(value => value !== option.value) : [...values, option.value]);
  return <div className="adm-search-picker adm-search-picker-multiple" ref={root}>
    <button ref={triggerRef} type="button" className="adm-search-picker-trigger" role="combobox" aria-expanded={open} aria-haspopup="listbox" aria-required={required} disabled={disabled} onClick={() => setOpen(current => !current)}>
      <span className="adm-search-picker-value">{values.length ? <><strong>{values.length} موظف محدد</strong><small>{selectedOptions.slice(0, 2).map(option => option.label).join("، ")}{values.length > 2 ? " +" + (values.length - 2) : ""}</small></> : placeholder}</span><span className="adm-search-picker-chevron" aria-hidden="true">⌄</span>
    </button>
    {open && <div className="adm-search-picker-popover" dir="rtl">
      <div className="adm-search-picker-search"><span aria-hidden="true">⌕</span><input ref={searchRef} type="search" value={query} placeholder="ابحث بالاسم أو الكود..." aria-label="ابحث داخل الموظفين" onChange={event => { setQuery(event.target.value); setActive(0); }} onKeyDown={event => {
        if (event.key === "ArrowDown") { event.preventDefault(); setActive(index => Math.min(index + 1, filtered.length - 1)); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setActive(index => Math.max(index - 1, 0)); }
        else if (event.key === "Enter" && filtered[active]) { event.preventDefault(); toggle(filtered[active]); }
        else if (event.key === "Escape") { event.preventDefault(); close(); triggerRef.current?.focus(); }
      }} /></div>
      <div className="adm-search-picker-options" role="listbox" aria-multiselectable="true" aria-label={placeholder}>
        {filtered.length ? filtered.map((option, index) => { const checked = values.includes(option.value); return <button type="button" role="option" aria-selected={checked} className={"adm-search-picker-option" + (index === active ? " is-active" : "") + (checked ? " is-selected" : "")} key={option.value} onMouseEnter={() => setActive(index)} onClick={() => toggle(option)}>
          <span className={"adm-search-picker-checkbox" + (checked ? " is-checked" : "")} aria-hidden="true">{checked ? "✓" : ""}</span><span className="adm-search-picker-option-copy"><strong>{option.label}</strong>{option.description && <small>{option.description}</small>}</span>
        </button>; }) : <div className="adm-search-picker-empty">لا توجد نتائج مطابقة</div>}
      </div>
      <div className="adm-search-picker-footer"><span>{values.length} مختار · {filtered.length} نتيجة</span><button type="button" onClick={() => onChange([])} disabled={!values.length}>إلغاء التحديد</button><button type="button" className="is-done" onClick={() => { close(); triggerRef.current?.focus(); }}>تم</button></div>
    </div>}
  </div>;
}
