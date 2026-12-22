"""Generate FAKE student documents for testing. Every value is invented."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "samples"


def font(size):
    for name in ("DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


DOCS = {
    "aadhaar": ["SAMPLE AADHAAR CARD", "Name: Asha Ramesh Patil", "Date of Birth: 14/08/2005",
                "Gender: Female", "Aadhaar No: 9999 9999 0019", "Mobile: 9000000001",
                "Address: Flat 12, Sample Nagar, Test Road", "Village: Demopur", "Taluka: Haveli",
                "District: Pune", "State: Maharashtra", "Pin Code: 411001"],
    "income_certificate": ["SAMPLE INCOME CERTIFICATE", "Certificate No: INC-TEST-2026-0042",
                           "Name of Applicant: Asha Ramesh Patil", "Father Name: Ramesh Bapu Patil",
                           "Mother Name: Sunita Ramesh Patil", "Annual Family Income: Rs. 1,80,000"],
    "caste_certificate": ["SAMPLE CASTE CERTIFICATE", "Certificate No: CST-TEST-2024-0107",
                          "Name of Applicant: Asha Ramesh Patil", "Caste: Kunbi", "Category: OBC"],
    "domicile_certificate": ["SAMPLE DOMICILE CERTIFICATE", "Certificate No: DOM-TEST-2023-0311",
                             "Name: Asha Ramesh Patil", "State: Maharashtra"],
    "ssc_marksheet": ["SAMPLE SSC MARKSHEET", "Board: Maharashtra State Board",
                      "Candidate Name: Asha Ramesh Patil", "Passing Year: 2021", "Percentage: 88.40%"],
    "hsc_marksheet": ["SAMPLE HSC MARKSHEET", "Board: Maharashtra State Board",
                      "Candidate Name: Asha Ramesh Patil", "Passing Year: 2023", "Percentage: 81.67%"],
    "bonafide": ["SAMPLE BONAFIDE CERTIFICATE", "Student Name: Asha Ramesh Patil",
                 "College Name: Demo College of Engineering, Pune", "Course: B.E. Computer Engineering",
                 "Current Year: Third Year", "Admission Year: 2024", "Enrollment No: PRN-TEST-778812",
                 "Email: asha.patil@example.com"],
}

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, lines in DOCS.items():
        img = Image.new("RGB", (1100, 140 + 62 * len(lines)), "white")
        d = ImageDraw.Draw(img)
        d.rectangle([10, 10, 1090, img.height - 10], outline="black", width=3)
        for i, line in enumerate(lines):
            d.text((50, 40 + i * 62), line, fill="black", font=font(40 if i == 0 else 30))
        d.text((50, img.height - 60), "FICTIONAL TEST DATA - NOT A REAL DOCUMENT", fill="#b00", font=font(26))
        img.save(OUT / f"{name}.png", optimize=True)
    print("wrote", len(DOCS), "sample documents to", OUT)
