import gspread
from oauth2client.service_account import ServiceAccountCredentials
from selenium import webdriver
import selenium.webdriver.edge.webdriver 
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import time
import re
import random
from datetime import datetime

# --- CONFIGURATION ---
# Target: WB2 Masterlist
SHEET_URL = "https://docs.google.com/spreadsheets/d/1xEdhn2d7ju1BzdQaYwvNfEKX1kZ2Da-TJZaMWZIAe-I/edit"
BASE_URL = "https://medixhms.com/Live/MedixV2/" 
MEDIX_LEGACY_URL = "https://medixhms.com/LIVE/MedixHMS/"

def connect_to_masterlist():
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
    client = gspread.authorize(creds)
    wb = client.open_by_url(SHEET_URL)
    return wb.worksheet("masterlist")

def get_billing_requirements_robust(driver):
    """Scans for items and filters out those with Credit Notes (Cancellations)."""
    requirements = []
    try:
        sections = driver.find_elements(By.TAG_NAME, "p-fieldset")
        for section in sections:
            header_el = section.find_elements(By.CLASS_NAME, "text-xl")
            if not header_el: continue
            header = header_el[0].get_attribute("innerText").strip().upper()
            
            if "XRAY" in header or "LABORATORY" in header:
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", section)
                toggler = section.find_element(By.CLASS_NAME, "p-fieldset-toggler")
                if "pi-plus" in toggler.get_attribute("class"):
                    driver.execute_script("arguments[0].click();", toggler)
                    time.sleep(0.5)
                
                # Find all table rows in this section
                rows = section.find_elements(By.CSS_SELECTOR, "tbody tr")
                for r in rows:
                    try:
                        cells = r.find_elements(By.TAG_NAME, "td")
                        if len(cells) < 5: continue
                        
                        item_desc = cells[1].get_attribute("innerText").strip().upper()
                        # Column Index 4 is the Credit Note column in the HTML structure
                        credit_note_val = cells[4].get_attribute("innerText").strip().replace(",", "")
                        
                        # Logic: If Credit Note > 0, the item is cancelled. Skip it.
                        if float(credit_note_val) > 0:
                            continue
                            
                        if "XRAY" in header:
                            requirements.append({"item": item_desc, "area": "RADIOLOGY"})
                        elif "LABORATORY" in header:
                            if any(x in item_desc for x in ["ECG", "ABG", "ELECTROCARDIOGRAPHY", "ARTERIAL BLOOD GAS"]):
                                requirements.append({"item": item_desc, "area": "DIAGNOSTIC"})
                    except: continue
    except: pass
    return requirements

def is_bill_only_case(driver):
    """Flicks to Tab 2 to check if it's a Bill Only case."""
    try:
        tabs = driver.find_elements(By.CLASS_NAME, "p-tabview-title")
        app_tab = [t for t in tabs if "APPLICATION ENTRY" in t.get_attribute("innerText").upper()][0]
        proc_tab = [t for t in tabs if "PROCESSING" in t.get_attribute("innerText").upper()][0]
        
        parent_li = proc_tab.find_element(By.XPATH, "./ancestor::li")
        is_posted = "p-disabled" not in parent_li.get_attribute("class")
        if not is_posted: return True

        driver.execute_script("arguments[0].click();", app_tab)
        cat_text = ""
        for _ in range(5):
            try:
                cat_text = driver.find_element(By.CSS_SELECTOR, "#drpMemberCategory .p-dropdown-label").get_attribute("innerText").strip().upper()
                if cat_text and "SELECT" not in cat_text: break
            except: pass
            time.sleep(0.2)
            
        driver.execute_script("arguments[0].click();", [t for t in tabs if "BILLING" in t.get_attribute("innerText").upper()][0])
        return "SELECT" in cat_text or not cat_text
    except: return True

def find_last_data_row(sheet):
    """Finds the true bottom of the data based on Column A."""
    col_a = sheet.col_values(1)
    for i in range(len(col_a) - 1, -1, -1):
        if col_a[i].strip(): return i + 1
    return 1

def run_bot():
    edge_options = EdgeOptions()
    edge_options.add_argument('--ignore-certificate-errors')
    edge_options.add_experimental_option('excludeSwitches', ['enable-logging'])
    edge_options.add_experimental_option("detach", True)
    driver = webdriver.Edge(options=edge_options)
    
    driver.get(MEDIX_LEGACY_URL)
    driver.execute_script(f"window.open('{BASE_URL}', '_blank');") 
    driver.switch_to.window(driver.window_handles[1])
    
    print("ACTION: Log in. Open patient profile. Type ID in Column B of Masterlist.")
    WebDriverWait(driver, 600).until(EC.presence_of_element_located((By.CLASS_NAME, "patientNo")))
    
    sheet = connect_to_masterlist()

    while True:
        try:
            # Range A:B (Name and ID)
            data = sheet.get("A1:B5000", pad_values=True)
            last_id_row = 0
            for i in range(len(data)-1, -1, -1):
                if data[i][1] and data[i][1].strip():
                    last_id_row = i
                    break

            for i in range(max(1, last_id_row - 30), last_id_row + 1):
                row_num = i + 1
                name_val = data[i][0].strip() if len(data[i]) > 0 else ""
                id_val = data[i][1].strip() if len(data[i]) > 1 else ""

                if id_val and not name_val:
                    try:
                        web_id_raw = driver.find_element(By.CLASS_NAME, "patientNo").get_attribute("innerText").strip()
                        web_id_clean = web_id_raw.replace("#", "").lstrip("0")
                        
                        if web_id_clean == id_val.lstrip("0"):
                            print(f"Syncing ID {web_id_clean}...")
                            
                            if is_bill_only_case(driver):
                                sheet.update_cell(row_num, 1, "BILL ONLY - SKIPPED")
                                continue

                            full_name = driver.find_element(By.CLASS_NAME, "fullName").get_attribute("innerText").strip()
                            encoder = driver.find_element(By.XPATH, "//p[contains(text(), 'WELCOME')]").get_attribute("innerText").replace("WELCOME, ", "").split(",")[0].strip()
                            
                            try: dch_web = driver.find_element(By.CLASS_NAME, "dischargeDateTime").get_attribute("innerText").strip()
                            except: dch_web = ""
                            reg_date = dch_web.split(" ")[0] if dch_web else "NOT DISCHARGED"

                            bill_items = get_billing_requirements_robust(driver)
                            
                            if not bill_items:
                                sheet.update_cell(row_num, 1, f"{full_name} (NO RAD/DIAG)")
                                continue

                            today_str = datetime.now().strftime("%m/%d/%Y")
                            
                            # 1. Fill current row
                            first = bill_items[0]
                            # A:Name, B:ID, C:Dept, D:Date, E:Item, F:Area, G:Encoder, H:Today, I:Status
                            row1 = [full_name, int(id_val), "EMERGENCY", reg_date, first['item'], first['area'], encoder, today_str, "PENDING"]
                            sheet.update(values=[row1], range_name=f"A{row_num}:I{row_num}", value_input_option='USER_ENTERED')

                            # 2. Append extras to the absolute bottom
                            if len(bill_items) > 1:
                                extra_rows = []
                                for item in bill_items[1:]:
                                    extra_rows.append([full_name, int(id_val), "EMERGENCY", reg_date, item['item'], item['area'], encoder, today_str, "PENDING"])
                                
                                bottom = find_last_data_row(sheet)
                                sheet.update(values=extra_rows, range_name=f"A{bottom+1}:I{bottom + len(extra_rows)}", value_input_option='USER_ENTERED')

                            print(f"✅ Logged {len(bill_items)} items for {full_name}")
                    except: pass
            time.sleep(1.5)
        except Exception as e:
            if "Token" in str(e): sheet = connect_to_masterlist()
            time.sleep(5)

if __name__ == "__main__":
    run_bot()