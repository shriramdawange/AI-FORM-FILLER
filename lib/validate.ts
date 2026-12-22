import { z } from "zod";
import { FIELD_KEYS, type Profile } from "./fields";

// Verhoeff checksum used by Aadhaar numbers.
const D = ["0123456789", "1234067895", "2340178956", "3401289567", "4012395678", "5987604321", "6598710432", "7659821043", "8765932104", "9876543210"];
const P = ["0123456789", "1576283094", "5803796142", "8916043527", "9453126870", "4286573901", "2793806415", "7046913258"];
export function verhoeffValid(num: string) {
  let c = 0;
  [...num].reverse().forEach((digit, i) => { c = Number(D[c][Number(P[i % 8][Number(digit)])]); });
  return c === 0;
}

const year = z.string().regex(/^(19|20)\d{2}$/, "Enter a 4-digit year");
const percent = z.string().refine((v) => /^\d{1,3}(\.\d{1,2})?$/.test(v) && Number(v) <= 100, "Percentage must be 0–100");
const personName = z.string().regex(/^[\p{L}][\p{L} .'-]*$/u, "Name contains unexpected characters");

const RULES: Record<string, z.ZodType<string>> = {
  fullName: personName, firstName: personName, middleName: personName, lastName: personName,
  fatherName: personName, motherName: personName,
  dob: z.string().refine((v) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return false;
    const d = new Date(`${v}T00:00:00Z`);
    const age = (Date.now() - d.getTime()) / 31_557_600_000;
    return !Number.isNaN(d.getTime()) && d.toISOString().startsWith(v) && age > 10 && age < 80;
  }, "Use a real date of birth (YYYY-MM-DD)"),
  gender: z.enum(["Male", "Female", "Transgender"]),
  aadhaar: z.string().regex(/^\d{12}$/, "Aadhaar must be 12 digits").refine(verhoeffValid, "Aadhaar checksum failed (likely a misread digit)"),
  mobile: z.string().regex(/^[6-9]\d{9}$/, "Mobile must be 10 digits starting 6–9"),
  email: z.email("Invalid email"),
  annualIncome: z.string().regex(/^\d{1,9}$/, "Income must be digits only"),
  pincode: z.string().regex(/^[1-9]\d{5}$/, "PIN code must be 6 digits"),
  sscYear: year, hscYear: year, admissionYear: year,
  sscPercentage: percent, hscPercentage: percent,
};

/** Bring common document formats into the canonical form. Never invents information. */
export function normalize(key: string, raw: string): string {
  const v = raw.replace(/\s+/g, " ").trim();
  if (key === "aadhaar" || key === "pincode") return v.replace(/[\s-]/g, "");
  if (key === "mobile") return v.replace(/[\s-]/g, "").replace(/^(\+91|0(?=\d{10}$))/, "");
  if (key === "annualIncome") return v.replace(/(rs\.?|inr|₹|\/-|,|\s)/gi, "").replace(/\.0+$/, "");
  if (key.endsWith("Percentage")) return v.replace(/\s*%/, "").replace(/\s/g, "");
  if (key.endsWith("Year") && key !== "currentYear") return v.replace(/\s/g, "");
  if (key === "email") return v.replace(/\s/g, "").toLowerCase();
  if (key === "gender") return /^f/i.test(v) ? "Female" : /^m/i.test(v) ? "Male" : /^t/i.test(v) ? "Transgender" : v;
  if (key === "dob") {
    const m = v.replace(/\s/g, "").match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/);
    if (m) return `${m[3]}-${m[2].padStart(2, "0")}-${m[1].padStart(2, "0")}`; // Indian DD/MM/YYYY
  }
  return v;
}

export function validateField(key: string, value: string): string | null {
  const rule = RULES[key];
  if (!rule) return value.length > 300 ? "Value is too long" : null;
  const result = rule.safeParse(value);
  return result.success ? null : result.error.issues[0].message;
}

export function validateProfile(profile: Profile) {
  const errors: Record<string, string> = {};
  for (const [key, value] of Object.entries(profile)) {
    const problem = value && validateField(key, value);
    if (problem) errors[key] = problem;
  }
  return errors;
}

/** Accept only known keys with non-empty string values. */
export const ProfileSchema = z.record(z.string(), z.string().max(300)).transform((obj) => {
  const out: Profile = {};
  for (const key of FIELD_KEYS) {
    const v = obj[key] ? normalize(key, obj[key]) : "";
    if (v) out[key] = v;
  }
  return out;
});
