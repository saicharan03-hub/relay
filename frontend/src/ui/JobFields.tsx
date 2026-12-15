import { useEffect, useState } from "react";
import type { FieldSpec, JobType } from "../lib/types";

/** Picks a job type and renders its payload form from the field specs the server publishes. */
export function useJobFields(types: JobType[]) {
  const [typeName, setTypeName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const spec = types.find((t) => t.name === typeName);

  useEffect(() => { if (!typeName && types.length) setTypeName((types.find((t) => t.name !== "noop") ?? types[0]).name); }, [types, typeName]);
  useEffect(() => { if (spec) setValues(Object.fromEntries(spec.fields.map((f) => [f.name, String(f.default)]))); }, [typeName]); // eslint-disable-line react-hooks/exhaustive-deps

  const payload = () => Object.fromEntries((spec?.fields ?? []).map((f: FieldSpec) => [f.name, f.type === "number" ? Number(values[f.name]) : values[f.name]]));
  return { typeName, setTypeName, spec, values, setValues, payload };
}

export function TypePicker({ types, value, onChange }: { types: JobType[]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="type-grid" role="radiogroup" aria-label="Job type">
      {types.filter((t) => t.name !== "noop").map((t) => (
        <button type="button" key={t.name} role="radio" aria-checked={t.name === value} className={t.name === value ? "on" : ""} onClick={() => onChange(t.name)}>
          <b>{t.title}</b><span>{t.description.split(".")[0]}</span>
        </button>
      ))}
    </div>
  );
}

export function FieldInputs({ spec, values, setValues }: { spec?: JobType; values: Record<string, string>; setValues: (v: Record<string, string>) => void }) {
  if (!spec || spec.fields.length === 0) return null;
  return (
    <div className="fields">
      {spec.fields.map((f) => (
        <label key={f.name} className={f.type === "textarea" ? "full" : ""}>{f.label}
          {f.type === "textarea" ? (
            <textarea rows={3} value={values[f.name] ?? ""} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
          ) : (
            <input type={f.type} min={f.min} max={f.max} step={f.step ?? (f.type === "number" ? 1 : undefined)} value={values[f.name] ?? ""}
                   onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
          )}
        </label>
      ))}
    </div>
  );
}
