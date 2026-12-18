"""Fictional master data for the mock company: vendors and an item catalogue.

All names, addresses, PANs, GSTINs and bank details are invented. GSTINs are built with a valid check character so the
validator treats them as well-formed; they do not belong to any real registration.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ItemTemplate:
    sku: str
    description: str
    hsn: str
    unit: str
    price_low: Decimal
    price_high: Decimal


@dataclass(frozen=True)
class VendorTemplate:
    name: str
    city: str
    state_code: str
    pan_type: str  # 4th PAN character: C company, F firm, P individual proprietor
    skus: tuple[str, ...]
    typical_invoice_inr: int  # median invoice size; history and clean invoices are drawn around it
    msme: bool
    terms_days: int
    bank: str


COMPANY_NAME = "Acme Manufacturing Pvt Ltd"
COMPANY_ADDRESS = "Plot 14, MIDC Bhosari, Pune 411026, Maharashtra"
COMPANY_STATE = "27"
COMPANY_PAN = "AAECA4821K"

BANKS = {
    "SAHY": "Sahyadri Co-operative Bank",
    "DKNB": "Deccan Kshetriya Bank",
    "UTKB": "Utkarsh Nagari Bank",
    "PRAB": "Prabhat Commercial Bank",
    "SMVB": "Samruddhi Vyapar Bank",
}

D = Decimal
ITEMS: tuple[ItemTemplate, ...] = (
    ItemTemplate("STL-SHT-2MM", "MS sheet 2 mm, 1250 x 2500", "72085110", "NOS", D(4200), D(5200)),
    ItemTemplate("STL-SHT-4MM", "MS sheet 4 mm, 1250 x 2500", "72085120", "NOS", D(8100), D(9600)),
    ItemTemplate("STL-PIPE-50", "ERW steel pipe 50 NB, 6 m", "73063090", "NOS", D(2300), D(2900)),
    ItemTemplate("STL-PIPE-25", "ERW steel pipe 25 NB, 6 m", "73063010", "NOS", D(1100), D(1450)),
    ItemTemplate("BRG-6205", "Deep groove ball bearing 6205-2RS", "84821011", "NOS", D(180), D(260)),
    ItemTemplate("BRG-6308", "Deep groove ball bearing 6308-ZZ", "84821012", "NOS", D(520), D(690)),
    ItemTemplate("BRG-TPR-30206", "Taper roller bearing 30206", "84822013", "NOS", D(610), D(780)),
    ItemTemplate("FST-HB-M12", "Hex bolt M12 x 50, grade 8.8", "73181500", "BOX", D(950), D(1250)),
    ItemTemplate("FST-NUT-M12", "Hex nut M12, grade 8", "73181600", "BOX", D(420), D(560)),
    ItemTemplate("FST-WSH-M12", "Plain washer M12", "73182200", "BOX", D(160), D(240)),
    ItemTemplate("TL-DRL-13", "Electric drill 13 mm, 750 W", "84672100", "NOS", D(3400), D(4300)),
    ItemTemplate("TL-AGR-100", "Angle grinder 100 mm, 850 W", "84672900", "NOS", D(2600), D(3300)),
    ItemTemplate("EL-CBL-4SQ", "Copper cable 4 sq mm, 90 m coil", "85444920", "COIL", D(5200), D(6400)),
    ItemTemplate("EL-CBL-2.5SQ", "Copper cable 2.5 sq mm, 90 m coil", "85444910", "COIL", D(3300), D(4100)),
    ItemTemplate("EL-MCB-32A", "MCB 32 A, double pole", "85362030", "NOS", D(390), D(520)),
    ItemTemplate("PMP-CEN-2HP", "Centrifugal pump 2 HP", "84137010", "NOS", D(14500), D(17800)),
    ItemTemplate("VLV-GATE-50", "Cast iron gate valve 50 mm", "84818030", "NOS", D(2100), D(2700)),
    ItemTemplate("LUB-HYD-68", "Hydraulic oil ISO VG 68, 210 L", "27101980", "BRL", D(21500), D(25500)),
    ItemTemplate("LUB-GRS-EP2", "EP2 grease, 18 kg", "27101990", "BKT", D(3100), D(3800)),
    ItemTemplate("PNT-ENM-20L", "Synthetic enamel paint, 20 L", "32081090", "PAIL", D(5400), D(6600)),
    ItemTemplate("PNT-PRM-20L", "Red oxide primer, 20 L", "32089090", "PAIL", D(3200), D(3900)),
    ItemTemplate("PKG-CRT-600", "Plastic crate 600 x 400 x 300", "39231090", "NOS", D(410), D(540)),
    ItemTemplate("PKG-BIN-50L", "HDPE storage bin 50 L", "39231020", "NOS", D(520), D(690)),
    ItemTemplate("RBR-GSK-150", "Rubber gasket 150 mm", "40169320", "NOS", D(85), D(130)),
    ItemTemplate("RBR-TYR-FLT", "Forklift tyre 6.50-10", "40112010", "NOS", D(7800), D(9400)),
    ItemTemplate("OFF-CHR-ERG", "Ergonomic office chair", "94033010", "NOS", D(6800), D(8900)),
    ItemTemplate("OFF-LAP-I5", "Laptop, i5, 16 GB, 512 GB SSD", "84713010", "NOS", D(52000), D(64000)),
    ItemTemplate("SAF-UNF-SET", "Work uniform set (shirt + trouser)", "62034200", "SET", D(780), D(990)),
    ItemTemplate("SAF-FAK-50", "First-aid dressing kit, 50 person", "30059040", "KIT", D(1450), D(1850)),
    ItemTemplate("SVC-FRT-PUN", "Road freight, full truck load", "996511", "TRIP", D(18000), D(26000)),
    ItemTemplate("SVC-AMC-CNC", "CNC machine maintenance visit", "998717", "VISIT", D(9500), D(13500)),
    ItemTemplate("SVC-IT-SUP", "IT support, monthly retainer", "998313", "MONTH", D(45000), D(65000)),
    ItemTemplate("SVC-SEC-GRD", "Security guard services, monthly", "998525", "MONTH", D(38000), D(52000)),
    ItemTemplate("AC-SPL-1.5T", "Split air conditioner 1.5 T, 5 star", "84151010", "NOS", D(36000), D(43000)),
    ItemTemplate("AUT-CLT-PLT", "Clutch plate assembly (forklift)", "87089300", "NOS", D(4200), D(5300)),
    ItemTemplate("CHM-DGR-50L", "Industrial degreaser, 50 L", "34029019", "CAN", D(4700), D(5800)),
)

VENDORS: tuple[VendorTemplate, ...] = (
    VendorTemplate("Sahyadri Steel Traders", "Pune", "27", "F", ("STL-SHT-2MM", "STL-SHT-4MM", "STL-PIPE-50", "STL-PIPE-25"), 900000, False, 30, "SAHY"),
    VendorTemplate("Kaveri Bearings Pvt Ltd", "Bengaluru", "29", "C", ("BRG-6205", "BRG-6308", "BRG-TPR-30206"), 42000, True, 45, "DKNB"),
    VendorTemplate("Narmada Fasteners", "Rajkot", "24", "F", ("FST-HB-M12", "FST-NUT-M12", "FST-WSH-M12"), 28000, True, 30, "UTKB"),
    VendorTemplate("Pune Precision Tools LLP", "Pune", "27", "F", ("TL-DRL-13", "TL-AGR-100"), 36000, True, 30, "SAHY"),
    VendorTemplate("Ganga Electricals", "Noida", "09", "F", ("EL-CBL-4SQ", "EL-CBL-2.5SQ", "EL-MCB-32A"), 48000, False, 30, "PRAB"),
    VendorTemplate("Coromandel Pumps and Valves Pvt Ltd", "Coimbatore", "33", "C", ("PMP-CEN-2HP", "VLV-GATE-50"), 55000, False, 45, "SMVB"),
    VendorTemplate("Deccan Lubricants", "Hyderabad", "36", "F", ("LUB-HYD-68", "LUB-GRS-EP2"), 52000, True, 30, "DKNB"),
    VendorTemplate("Aravali Paints and Coatings", "Jaipur", "08", "C", ("PNT-ENM-20L", "PNT-PRM-20L"), 38000, False, 30, "PRAB"),
    VendorTemplate("Konkan Packaging Industries", "Thane", "27", "C", ("PKG-CRT-600", "PKG-BIN-50L"), 31000, True, 30, "SAHY"),
    VendorTemplate("Malabar Rubber Products", "Kochi", "32", "F", ("RBR-GSK-150", "RBR-TYR-FLT"), 34000, True, 30, "SMVB"),
    VendorTemplate("Vindhya Office Systems", "Indore", "23", "C", ("OFF-CHR-ERG", "OFF-LAP-I5"), 210000, False, 30, "UTKB"),
    VendorTemplate("Hooghly Safety Supplies", "Kolkata", "19", "F", ("SAF-UNF-SET", "SAF-FAK-50"), 26000, True, 30, "PRAB"),
    VendorTemplate("Satpura Logistics", "Nagpur", "27", "P", ("SVC-FRT-PUN",), 44000, True, 15, "DKNB"),
    VendorTemplate("Tapti Industrial Services", "Nashik", "27", "F", ("SVC-AMC-CNC",), 33000, True, 30, "SAHY"),
    VendorTemplate("Nilgiri Infotech Solutions Pvt Ltd", "Bengaluru", "29", "C", ("SVC-IT-SUP",), 59000, False, 30, "SMVB"),
    VendorTemplate("Shivalik Cooling Systems", "Gurugram", "06", "C", ("AC-SPL-1.5T",), 240000, False, 30, "PRAB"),
    VendorTemplate("Panchnad Auto Components", "Ludhiana", "03", "F", ("AUT-CLT-PLT", "RBR-TYR-FLT"), 39000, True, 30, "UTKB"),
    VendorTemplate("Godavari Facility Management", "Vijayawada", "37", "C", ("SVC-SEC-GRD",), 47000, False, 30, "DKNB"),
    VendorTemplate("Chambal Cleaning Chemicals", "Gwalior", "23", "P", ("CHM-DGR-50L",), 27000, True, 30, "UTKB"),
    VendorTemplate("Mahi Engineering Works", "Vadodara", "24", "F", ("FST-HB-M12", "STL-PIPE-25", "VLV-GATE-50"), 35000, True, 30, "SMVB"),
)  # fmt: skip

# Vendors that exist only on invoices (unknown to the ERP) and look-alikes of real vendors.
UNKNOWN_VENDOR_NAMES = (
    ("Vaigai Hardware Mart", "Madurai", "33"),
    ("Sabarmati Tooling Co", "Ahmedabad", "24"),
    ("Kosi Industrial Supplies", "Patna", "10"),
    ("Tungabhadra Traders", "Hubballi", "29"),
)
LOOKALIKE = {
    "Kaveri Bearings Pvt Ltd": "Kaveri Bearing Pvt Ltd",
    "Narmada Fasteners": "Narmada Fastners",
    "Ganga Electricals": "Ganga Electrical",
    "Deccan Lubricants": "Deccan Lubricant Co",
    "Konkan Packaging Industries": "Konkan Packing Industries",
}
