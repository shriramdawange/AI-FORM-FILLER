/** The canonical student profile. The agent can only ever fill values stored under these keys. */
export type FieldDef = {
  key: string;
  label: string;
  group: "Personal" | "Family & income" | "Address" | "Category" | "Education";
  /** Phrases a form might use. Matched after lowercasing and removing punctuation. */
  synonyms: string[];
};

const f = (group: FieldDef["group"], key: string, label: string, ...synonyms: string[]): FieldDef => ({
  group, key, label, synonyms: [label.toLowerCase(), ...synonyms],
});

export const FIELDS: FieldDef[] = [
  f("Personal", "fullName", "Full name", "applicant name", "applicant full name", "name of applicant", "student name", "name of student", "candidate name", "name as per aadhaar"),
  f("Personal", "firstName", "First name", "given name"),
  f("Personal", "middleName", "Middle name"),
  f("Personal", "lastName", "Last name", "surname"),
  f("Personal", "dob", "Date of birth", "dob", "birth date"),
  f("Personal", "gender", "Gender", "sex"),
  f("Personal", "aadhaar", "Aadhaar number", "aadhaar", "aadhaar no", "aadhar number", "uid number"),
  f("Personal", "mobile", "Mobile number", "mobile", "mobile no", "phone number", "contact number", "whatsapp number"),
  f("Personal", "email", "Email", "email id", "email address", "e mail"),
  f("Family & income", "fatherName", "Father's name", "father name", "fathers name", "name of father"),
  f("Family & income", "motherName", "Mother's name", "mother name", "mothers name", "name of mother"),
  f("Family & income", "annualIncome", "Annual family income", "family income", "annual income", "yearly income", "income of family", "yearly household earnings", "household income"),
  f("Family & income", "incomeCertificateNo", "Income certificate number", "income certificate no"),
  f("Address", "addressLine", "Address", "address line", "permanent address", "residential address", "house no street", "correspondence address"),
  f("Address", "village", "Village / city", "village", "city", "town", "village city"),
  f("Address", "district", "District", "home district"),
  f("Address", "taluka", "Taluka", "tahsil", "tehsil", "taluk"),
  f("Address", "state", "State"),
  f("Address", "pincode", "PIN code", "pin", "pincode", "postal code", "zip code"),
  f("Category", "caste", "Caste", "sub caste"),
  f("Category", "category", "Category", "caste category", "social category", "reservation category"),
  f("Category", "casteCertificateNo", "Caste certificate number", "caste certificate no"),
  f("Category", "domicileCertificateNo", "Domicile certificate number", "domicile certificate no"),
  f("Education", "collegeName", "College name", "name of college", "institute name", "name of institute", "institution name"),
  f("Education", "courseName", "Course name", "course", "programme", "program name", "branch"),
  f("Education", "currentYear", "Current year of study", "current year", "year of study", "studying in year"),
  f("Education", "admissionYear", "Admission year", "year of admission"),
  f("Education", "enrollmentNo", "Enrollment number", "prn", "enrollment no", "registration number", "roll number"),
  f("Education", "sscBoard", "SSC board", "10th board"),
  f("Education", "sscYear", "SSC passing year", "10th passing year", "ssc year of passing"),
  f("Education", "sscPercentage", "SSC percentage", "10th percentage", "ssc marks percentage"),
  f("Education", "hscBoard", "HSC board", "12th board"),
  f("Education", "hscYear", "HSC passing year", "12th passing year", "hsc year of passing"),
  f("Education", "hscPercentage", "HSC percentage", "12th percentage", "hsc marks percentage"),
];

export const FIELD_KEYS = FIELDS.map((x) => x.key);
export type Profile = Record<string, string>;
