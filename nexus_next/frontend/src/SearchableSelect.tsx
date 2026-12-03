import { Children, isValidElement, useEffect, useId, useMemo, useRef, useState, type ChangeEvent, type ReactElement, type ReactNode, type RefObject, type SelectHTMLAttributes } from "react";

export type SearchableOption = { value: string; label: string; description?: string; disabled?: boolean };
const MAX_VISIBLE_OPTIONS = 100;
function useFilteredOptions(options: SearchableOption[], query: string, excludeDisabled = false) {
  const indexed = useMemo(() => options.map((option) => ({
    option,
    searchText: normalizeSearch(option.label + " " + (option.description || "")),
  })), [options]);
  return useMemo(() => {
    const term = normalizeSearch(query);
    return indexed.filter(({ option, searchText }) =>
      (!term || searchText.includes(term)) && (!excludeDisabled || !option.disabled)
    ).map(({ option }) => option);
  }, [indexed, query, excludeDisabled]);
}

function normalizeSearch(value: string) {
  return value.toLocaleLowerCase("ar").normalize("NFD").replace(/[\u064B-\u065F\u0670\u0640]/g, "").replace(/[أإآٱ]/g, "ا").replace(/(^|\s)ال(?=\S{3,})/g, "$1").trim();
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
  const [open, setOpen] = useState(false), [query, setQuery] = useState(""), [active, setActive] = useState(0), [visibleCount, setVisibleCount] = useState(MAX_VISIBLE_OPTIONS);
  const listboxId = useId();
  const root = useRef<HTMLDivElement>(null), searchRef = useRef<HTMLInputElement>(null), triggerRef = useRef<HTMLButtonElement>(null);
  const selected = options.find(option => option.value === value);
  const filtered = useFilteredOptions(options, query, true);
  const visibleOptions = filtered.slice(0, visibleCount);
  const close = () => { setOpen(false); setQuery(""); };
  useDismiss(open, close, root);
  useEffect(() => { if (open) { setActive(0); setVisibleCount(MAX_VISIBLE_OPTIONS); searchRef.current?.focus(); } }, [open]);
  const choose = (option: SearchableOption) => { onChange(option.value); close(); triggerRef.current?.focus(); };
  return <div className="adm-search-picker" ref={root}>
    <button ref={triggerRef} type="button" className="adm-search-picker-trigger" role="combobox" aria-label={ariaLabel || placeholder} aria-expanded={open} aria-haspopup="listbox" aria-required={required} disabled={disabled} onClick={() => setOpen(current => !current)}>
      <span className={selected ? "adm-search-picker-value" : "adm-search-picker-placeholder"}>{selected ? <><strong>{selected.label}</strong>{selected.description && <small>{selected.description}</small>}</> : placeholder}</span><span className="adm-search-picker-chevron" aria-hidden="true">⌄</span>
    </button>
    {required && <span className="adm-picker-required" aria-hidden="true">*</span>}
    {open && <div className="adm-search-picker-popover" dir="rtl">
      <div className="adm-search-picker-search"><span aria-hidden="true">⌕</span><input ref={searchRef} type="search" value={query} placeholder="ابحث بالاسم أو الكود..." aria-label="ابحث داخل القائمة" aria-controls={listboxId} aria-activedescendant={filtered[active] ? `${listboxId}-option-${active}` : undefined} onChange={event => { setQuery(event.target.value); setActive(0); setVisibleCount(MAX_VISIBLE_OPTIONS); }} onKeyDown={event => {
        if (event.key === "ArrowDown") { event.preventDefault(); setActive(index => { const next = Math.min(index + 1, filtered.length - 1); if (next >= visibleCount) setVisibleCount(Math.min(next + 1, filtered.length)); return next; }); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setActive(index => Math.max(index - 1, 0)); }
        else if (event.key === "Enter" && filtered[active]) { event.preventDefault(); choose(filtered[active]); }
        else if (event.key === "Escape") { event.preventDefault(); close(); triggerRef.current?.focus(); }
      }} /></div>
      <div id={listboxId} className="adm-search-picker-options" role="listbox" aria-label={ariaLabel || placeholder}>
        {filtered.length ? visibleOptions.map((option, index) => <button id={`${listboxId}-option-${index}`} type="button" role="option" aria-selected={option.value === value} className={"adm-search-picker-option" + (index === active ? " is-active" : "") + (option.value === value ? " is-selected" : "")} key={option.value} onMouseEnter={() => setActive(index)} onClick={() => choose(option)}>
          <span className="adm-search-picker-option-copy"><strong>{option.label}</strong>{option.description && <small>{option.description}</small>}</span>{option.value === value && <span className="adm-search-picker-check" aria-hidden="true">✓</span>}
        </button>) : <div className="adm-search-picker-empty">لا توجد نتائج مطابقة</div>}
      </div>{filtered.length > visibleOptions.length && <button type="button" className="adm-search-picker-more" onClick={() => setVisibleCount((count) => Math.min(count + MAX_VISIBLE_OPTIONS, filtered.length))}>عرض المزيد ({visibleOptions.length} من {filtered.length})</button>}<div className="adm-search-picker-footer">{filtered.length} نتيجة</div>
    </div>}
  </div>;
}
type MultiProps = { options: SearchableOption[]; values: string[]; onChange: (values: string[]) => void; placeholder?: string; required?: boolean; disabled?: boolean };
export function SearchableMultiSelect({ options, values, onChange, placeholder = "اختر الموظفين", required = false, disabled = false }: MultiProps) {
  const [open, setOpen] = useState(false), [query, setQuery] = useState(""), [active, setActive] = useState(0), [visibleCount, setVisibleCount] = useState(MAX_VISIBLE_OPTIONS);
  const listboxId = useId();
  const root = useRef<HTMLDivElement>(null), searchRef = useRef<HTMLInputElement>(null), triggerRef = useRef<HTMLButtonElement>(null);
  const selectedOptions = options.filter(option => values.includes(option.value));
  const filtered = useFilteredOptions(options, query);
  const visibleOptions = filtered.slice(0, visibleCount);
  const close = () => { setOpen(false); setQuery(""); };
  useDismiss(open, close, root);
  useEffect(() => { if (open) { setActive(0); setVisibleCount(MAX_VISIBLE_OPTIONS); searchRef.current?.focus(); } }, [open]);
  const toggle = (option: SearchableOption) => onChange(values.includes(option.value) ? values.filter(value => value !== option.value) : [...values, option.value]);
  return <div className="adm-search-picker adm-search-picker-multiple" ref={root}>
    <button ref={triggerRef} type="button" className="adm-search-picker-trigger" role="combobox" aria-expanded={open} aria-haspopup="listbox" aria-required={required} disabled={disabled} onClick={() => setOpen(current => !current)}>
      <span className="adm-search-picker-value">{values.length ? <><strong>{values.length} موظف محدد</strong><small>{selectedOptions.slice(0, 2).map(option => option.label).join("، ")}{values.length > 2 ? " +" + (values.length - 2) : ""}</small></> : placeholder}</span><span className="adm-search-picker-chevron" aria-hidden="true">⌄</span>
    </button>
    {open && <div className="adm-search-picker-popover" dir="rtl">
      <div className="adm-search-picker-search"><span aria-hidden="true">⌕</span><input ref={searchRef} type="search" value={query} placeholder="ابحث بالاسم أو الكود..." aria-label="ابحث داخل الموظفين" aria-controls={listboxId} aria-activedescendant={filtered[active] ? `${listboxId}-option-${active}` : undefined} onChange={event => { setQuery(event.target.value); setActive(0); setVisibleCount(MAX_VISIBLE_OPTIONS); }} onKeyDown={event => {
        if (event.key === "ArrowDown") { event.preventDefault(); setActive(index => { const next = Math.min(index + 1, filtered.length - 1); if (next >= visibleCount) setVisibleCount(Math.min(next + 1, filtered.length)); return next; }); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setActive(index => Math.max(index - 1, 0)); }
        else if (event.key === "Enter" && filtered[active]) { event.preventDefault(); toggle(filtered[active]); }
        else if (event.key === "Escape") { event.preventDefault(); close(); triggerRef.current?.focus(); }
      }} /></div>
      <div id={listboxId} className="adm-search-picker-options" role="listbox" aria-multiselectable="true" aria-label={placeholder}>
        {filtered.length ? visibleOptions.map((option, index) => { const checked = values.includes(option.value); return <button id={`${listboxId}-option-${index}`} type="button" role="option" aria-selected={checked} className={"adm-search-picker-option" + (index === active ? " is-active" : "") + (checked ? " is-selected" : "")} key={option.value} onMouseEnter={() => setActive(index)} onClick={() => toggle(option)}>
          <span className={"adm-search-picker-checkbox" + (checked ? " is-checked" : "")} aria-hidden="true">{checked ? "✓" : ""}</span><span className="adm-search-picker-option-copy"><strong>{option.label}</strong>{option.description && <small>{option.description}</small>}</span>
        </button>; }) : <div className="adm-search-picker-empty">لا توجد نتائج مطابقة</div>}
      </div>
      {filtered.length > visibleOptions.length && <button type="button" className="adm-search-picker-more" onClick={() => setVisibleCount((count) => Math.min(count + MAX_VISIBLE_OPTIONS, filtered.length))}>عرض المزيد ({visibleOptions.length} من {filtered.length})</button>}
      <div className="adm-search-picker-footer"><span>{values.length} مختار · {filtered.length} نتيجة</span><button type="button" onClick={() => onChange([])} disabled={!values.length}>إلغاء التحديد</button><button type="button" className="is-done" onClick={() => { close(); triggerRef.current?.focus(); }}>تم</button></div>
    </div>}
  </div>;
}


type NativeOptionProps = { value?: string | number; disabled?: boolean; children?: ReactNode };
function optionLabel(children: ReactNode): string {
  return Children.toArray(children).map((child) => {
    if (typeof child === "string" || typeof child === "number") return String(child);
    if (isValidElement<{ children?: ReactNode }>(child)) return optionLabel(child.props.children);
    return "";
  }).join("").trim();
}
function collectNativeOptions(children: ReactNode, groupDisabled = false): SearchableOption[] {
  return Children.toArray(children).flatMap((child) => {
    if (!isValidElement<NativeOptionProps>(child)) return [];
    const element = child as ReactElement<NativeOptionProps>;
    if (element.type === "option") {
      const label = optionLabel(element.props.children);
      const value = String(element.props.value ?? label);
      return [{ value, label: label || value, disabled: groupDisabled || Boolean(element.props.disabled) }];
    }
    if (element.type === "optgroup") return collectNativeOptions(element.props.children, groupDisabled || Boolean(element.props.disabled));
    return [];
  });
}
type SearchableNativeSelectProps = Omit<SelectHTMLAttributes<HTMLSelectElement>, "onChange" | "children" | "value"> & {
  children: ReactNode;
  value?: string | number | readonly string[];
  onChange?: (event: ChangeEvent<HTMLSelectElement>) => void;
  placeholder?: string;
};
export function SearchableNativeSelect({ children, value, defaultValue, onChange, placeholder, required = false, disabled = false, multiple = false, className, style, id, name, ...attributes }: SearchableNativeSelectProps) {
  const options = useMemo(() => collectNativeOptions(children), [children]);
  const values = Array.isArray(value) ? value.map(String) : value === undefined ? (Array.isArray(defaultValue) ? defaultValue.map(String) : defaultValue === undefined ? [] : [String(defaultValue)]) : [String(value)];
  const selected = options.filter((option) => values.includes(option.value));
  const [open, setOpen] = useState(false), [query, setQuery] = useState(""), [active, setActive] = useState(0), [visibleCount, setVisibleCount] = useState(MAX_VISIBLE_OPTIONS);
  const [draftValues, setDraftValues] = useState<string[]>(values);
  const listboxId = useId();
  const root = useRef<HTMLDivElement>(null), searchRef = useRef<HTMLInputElement>(null), triggerRef = useRef<HTMLButtonElement>(null);
  const filtered = useFilteredOptions(options, query, true);
  const visibleOptions = filtered.slice(0, visibleCount);
  const close = () => { setOpen(false); setQuery(""); setDraftValues(values); };
  useDismiss(open, close, root);
  useEffect(() => { if (open) { setActive(0); setVisibleCount(MAX_VISIBLE_OPTIONS); setDraftValues(values); searchRef.current?.focus(); } }, [open]);
  const emit = (next: string[]) => {
    const selectedOptions = next.map((item) => ({ value: item })) as unknown as HTMLCollectionOf<HTMLOptionElement>;
    onChange?.({ target: { value: next[0] ?? "", selectedOptions } } as ChangeEvent<HTMLSelectElement>);
  };
  const choose = (option: SearchableOption) => {
    if (multiple) { setDraftValues((old) => old.includes(option.value) ? old.filter((item) => item !== option.value) : [...old, option.value]); return; }
    emit([option.value]); close(); triggerRef.current?.focus();
  };
  const shown = multiple ? options.filter((option) => draftValues.includes(option.value)) : selected;
  const display = multiple ? (values.length ? `${values.length} عناصر محددة` : (placeholder || "اختر")) : (shown[0]?.label || placeholder || "اختر");
  return <div className={"adm-search-picker adm-search-native-picker" + (multiple ? " adm-search-picker-multiple" : "") + (className ? " " + className : "")} ref={root} style={style}>
    <select className="adm-search-picker-native-proxy" id={id ? id + "-native" : undefined} name={name} value={multiple ? values : (values[0] ?? "")} required={required} disabled={disabled} multiple={multiple} tabIndex={-1} aria-hidden="true" onChange={() => {}}>
      <option value="" />
      {options.filter((option) => values.includes(option.value) && option.value !== "").map((option) => <option key={option.value} value={option.value} disabled={option.disabled}>{option.label}</option>)}
    </select>
    <button ref={triggerRef} id={id} type="button" className="adm-search-picker-trigger" role="combobox" aria-label={attributes["aria-label"] || placeholder || "اختر"} aria-expanded={open} aria-haspopup="listbox" aria-required={required} disabled={disabled} title={attributes.title} onClick={() => setOpen((current) => !current)}>
      <span className={values.length ? "adm-search-picker-value" : "adm-search-picker-placeholder"}><strong>{display}</strong>{multiple && values.length > 0 && <small>{shown.slice(0, 2).map((option) => option.label).join("، ")}{values.length > 2 ? " +" + (values.length - 2) : ""}</small>}</span><span className="adm-search-picker-chevron" aria-hidden="true">⌄</span>
    </button>
    {required && <span className="adm-picker-required" aria-hidden="true">*</span>}
    {open && <div className="adm-search-picker-popover" dir="rtl">
      <div className="adm-search-picker-search"><span aria-hidden="true">⌕</span><input ref={searchRef} type="search" value={query} placeholder="ابحث بالاسم أو الكود..." aria-label="ابحث داخل القائمة" aria-controls={listboxId} aria-activedescendant={filtered[active] ? `${listboxId}-option-${active}` : undefined} onChange={(event) => { setQuery(event.target.value); setActive(0); setVisibleCount(MAX_VISIBLE_OPTIONS); }} onKeyDown={(event) => {
        if (event.key === "ArrowDown") { event.preventDefault(); setActive((index) => { const next = Math.min(index + 1, filtered.length - 1); if (next >= visibleCount) setVisibleCount(Math.min(next + 1, filtered.length)); return next; }); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setActive((index) => Math.max(index - 1, 0)); }
        else if (event.key === "Enter" && filtered[active]) { event.preventDefault(); choose(filtered[active]); }
        else if (event.key === "Escape") { event.preventDefault(); close(); triggerRef.current?.focus(); }
      }} /></div>
      <div id={listboxId} className="adm-search-picker-options" role="listbox" aria-label={attributes["aria-label"] || placeholder || "الاختيارات"} aria-multiselectable={multiple || undefined}>
        {filtered.length ? visibleOptions.map((option, index) => {
          const isSelected = (multiple ? draftValues : values).includes(option.value);
          return <button id={`${listboxId}-option-${index}`} type="button" role="option" aria-selected={isSelected} className={"adm-search-picker-option" + (index === active ? " is-active" : "") + (isSelected ? " is-selected" : "")} key={option.value} onMouseEnter={() => setActive(index)} onClick={() => choose(option)}>
            {multiple && <span className={"adm-search-picker-checkbox" + (isSelected ? " is-checked" : "")}>{isSelected ? "✓" : ""}</span>}
            <span className="adm-search-picker-option-copy"><strong>{option.label}</strong></span>{isSelected && !multiple && <span className="adm-search-picker-check" aria-hidden="true">✓</span>}
          </button>;
        }) : <div className="adm-search-picker-empty">لا توجد نتائج مطابقة</div>}
      </div>
      {filtered.length > visibleOptions.length && <button type="button" className="adm-search-picker-more" onClick={() => setVisibleCount((count) => Math.min(count + MAX_VISIBLE_OPTIONS, filtered.length))}>عرض المزيد ({visibleOptions.length} من {filtered.length})</button>}
      <div className="adm-search-picker-footer"><span>{filtered.length} نتيجة</span>{multiple && <button type="button" className="is-done" onClick={() => { emit(draftValues); close(); triggerRef.current?.focus(); }}>تم الاختيار ({draftValues.length})</button>}</div>
    </div>}
  </div>;
}
