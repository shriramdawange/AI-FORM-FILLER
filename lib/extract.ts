/** Rule-based extraction. Every value comes literally from the OCR text of an uploaded document. */
import { FIELDS, type Profile } from "./fields";
import { normalize, validateField } from "./validate";

export type Found = { key: string; value: string; source: string; method: "rules" | "ai" | "derived"; warning?: string };
export type DocumentText = { name: string; text: string };

/** "Date of Birth" -> a pattern that tolerates OCR adding or dropping spaces. */
const loose = (label: string) =>
  label.replace(/\s+/g, "").split("").map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s*");

type Rule = { key: string; labels: string[]; doc?: RegExp; value?: RegExp };
const RULES: Rule[] = [
  { key: "fullName", labels: ["Name of Applicant", "Applicant Name", "Student Name", "Candidate Name", "Full Name"] },
  { key: "fullName", labels: ["Name"] },
  { key: "fatherName", labels: ["Father's Name", "Father Name", "Name of Father"] },
  { key: "motherName", labels: ["Mother's Name", "Mother Name", "Name of Mother"] },
  { key: "dob", labels: ["Date of Birth", "DOB"], value: /\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{4}/ },
  { key: "gender", labels: ["Gender", "Sex"], value: /female|male|transgender/i },
  { key: "aadhaar", labels: ["Aadhaar No", "Aadhaar Number", "Aadhar No"], value: /\d{4}\s*\d{4}\s*\d{4}/ },
  { key: "mobile", labels: ["Mobile No", "Mobile Number", "Mobile"], value: /(\+91[\s-]*)?\d[\d\s-]{8,12}\d/ },
  { key: "email", labels: ["Email ID", "Email", "E-mail"], value: /\S+\s*@\s*\S+\.\s*\w+/ },
  { key: "annualIncome", labels: ["Annual Family Income", "Family Income", "Annual Income"], value: /(rs\.?|inr|₹)?\s*[\d,]+/i },
  { key: "addressLine", labels: ["Address"] },
  { key: "village", labels: ["Village", "City"] },
  { key: "taluka", labels: ["Taluka", "Tahsil", "Tehsil"] },
  { key: "district", labels: ["District"] },
  { key: "state", labels: ["State"] },
  { key: "pincode", labels: ["Pin Code", "Pincode", "PIN"], value: /\d{3}\s*\d{3}/ },
  { key: "category", labels: ["Category"], value: /open|obc|sc|st|vjnt|vj|nt|sbc|ews|sebc/i },
  { key: "caste", labels: ["Caste"] },
  { key: "incomeCertificateNo", labels: ["Certificate No", "Certificate Number"], doc: /income/i },
  { key: "casteCertificateNo", labels: ["Certificate No", "Certificate Number"], doc: /caste/i },
  { key: "domicileCertificateNo", labels: ["Certificate No", "Certificate Number"], doc: /domicile/i },
  { key: "collegeName", labels: ["College Name", "Name of College", "Institute Name"] },
  { key: "courseName", labels: ["Course Name", "Course"] },
  { key: "currentYear", labels: ["Current Year"] },
  { key: "admissionYear", labels: ["Admission Year", "Year of Admission"], value: /20\d\d/ },
  { key: "enrollmentNo", labels: ["Enrollment No", "Enrolment No", "PRN"] },
  { key: "sscBoard", labels: ["Board"], doc: /\bssc\b|secondary school certificate/i },
  { key: "sscYear", labels: ["Passing Year", "Year of Passing"], doc: /\bssc\b/i, value: /20\d\d/ },
  { key: "sscPercentage", labels: ["Percentage"], doc: /\bssc\b/i, value: /\d{1,3}(\s*\.\s*\d{1,2})?\s*%?/ },
  { key: "hscBoard", labels: ["Board"], doc: /\bhsc\b|higher secondary/i },
  { key: "hscYear", labels: ["Passing Year", "Year of Passing"], doc: /\bhsc\b/i, value: /20\d\d/ },
  { key: "hscPercentage", labels: ["Percentage"], doc: /\bhsc\b/i, value: /\d{1,3}(\s*\.\s*\d{1,2})?\s*%?/ },
];

export function extractFromText(doc: DocumentText): Found[] {
  const out = new Map<string, Found>();
  const lines = doc.text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  // The heading decides the document type (avoids "Caste Certificate No" leaking across documents).
  const heading = `${lines.slice(0, 2).join(" ")} ${doc.name.replace(/[_-]/g, " ")}`;
  for (const rule of RULES) {
    if (out.has(rule.key) || (rule.doc && !rule.doc.test(heading))) continue;
    for (const label of rule.labels) {
      // Label must start the line and be followed by a separator.
      const re = new RegExp(`^${loose(label)}\\s*[:\\-–]\\s*(.+)$`, "i");
      const match = lines.map((l) => l.match(re)).find(Boolean);
      if (!match) continue;
      const raw = rule.value ? match[1].match(rule.value)?.[0] : match[1];
      if (!raw) continue;
      let value = normalize(rule.key, raw);
      if (rule.key === "category") value = value.toUpperCase() === "OPEN" ? "Open" : value.toUpperCase();
      if (value) out.set(rule.key, { key: rule.key, value, source: doc.name, method: "rules" });
      break;
    }
  }
  return [...out.values()];
}

export type Conflict = { key: string; values: { value: string; source: string }[] };

const same = (a: string, b: string) => a.replace(/\W/g, "").toLowerCase() === b.replace(/\W/g, "").toLowerCase();

/** Merge per-document results. Disagreements are reported, never silently resolved. */
export function merge(found: Found[]) {
  const fields: Found[] = [];
  const conflicts: Conflict[] = [];
  for (const { key } of FIELDS) {
    const hits = found.filter((h) => h.key === key);
    if (!hits.length) continue;
    const distinct = hits.filter((h, i) => hits.findIndex((o) => same(o.value, h.value)) === i);
    if (distinct.length > 1) conflicts.push({ key, values: distinct.map(({ value, source }) => ({ value, source })) });
    const best = distinct[0];
    const problem = validateField(key, best.value);
    fields.push({ ...best, warning: distinct.length > 1 ? "Documents disagree" : problem ?? best.warning });
  }
  return { fields, conflicts, derived: deriveNameParts(fields) };
}

/** Split "First Middle Last". Only for exactly three words, and always flagged for review. */
function deriveNameParts(fields: Found[]): Found[] {
  const full = fields.find((x) => x.key === "fullName");
  const parts = full?.value.split(/\s+/) ?? [];
  if (!full || parts.length !== 3) return [];
  return ["firstName", "middleName", "lastName"]
    .map((key, i): Found => ({ key, value: parts[i], source: full.source, method: "derived", warning: "Split from full name — please check the order" }))
    .filter((d) => !fields.some((x) => x.key === d.key));
}

export function toProfile(found: Found[]): Profile {
  return Object.fromEntries(found.map((x) => [x.key, x.value]));
}
