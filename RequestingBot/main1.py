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
SHEET_URL = "https://docs.google.com/spreadsheets/d/1xEdhn2d7ju1BzdQaYwvNfEKX1kZ2Da-TJZaMWZIAe-I/edit"
BASE_URL = "https://medixhms.com/Live/MedixV2/" 
MEDIX_LEGACY_URL = "https://medixhms.com/LIVE/MedixHMS/"

def connect_to_masterlist():
    try:
        scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
        creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
        client = gspread.authorize(creds)
        wb = client.open_by_url(SHEET_URL)
        return wb.worksheet("masterlist")
    except Exception as e:
        print(f"Connection Error: {e}")
        return None

# ... [get_billing_requirements_robust and is_bill_only_case remain same] ...

def get_billing_requirements_robust(driver):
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
                    time.sleep(0.6)
                rows = section.find_elements(By.CSS_SELECTOR, "tbody tr")
                for r in rows:
                    try:
                        cells = r.find_elements(By.TAG_NAME, "td")
                        if len(cells) < 5: continue
                        item_desc = cells[1].get_attribute("innerText").strip().upper()
                        cn_val = cells[4].get_attribute("innerText").strip().replace(",", "")
                        if float(cn_val) > 0: continue
                        if "XRAY" in header: requirements.append({"item": item_desc, "area": "RADIOLOGY"})
                        elif "LABORATORY" in header:
                            if any(x in item_desc for x in ["ECG", "ABG", "ELECTROCARDIOGRAPHY", "ARTERIAL BLOOD GAS"]):
                                requirements.append({"item": item_desc, "area": "DIAGNOSTIC"})
                    except: continue
    except: pass
    return requirements

def is_bill_only_case(driver):
    try:
        tabs = driver.find_elements(By.CLASS_NAME, "p-tabview-title")
        app_tab = [t for t in tabs if "APPLICATION ENTRY" in t.get_attribute("innerText").upper()][0]
        proc_tab = [t for t in tabs if "PROCESSING" in t.get_attribute("innerText").upper()][0]
        is_posted = "p-disabled" not in proc_tab.find_element(By.XPATH, "./ancestor::li").get_attribute("class")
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

def find_last_data_row_accurate(sheet):
    """Finds the true bottom of the data based on Column A text."""
    col_a = sheet.col_values(1)
    for i in range(len(col_a) - 1, -1, -1):
        if col_a[i].strip(): return i + 1
    return 1

def run_bot():
    edge_options = EdgeOptions()
    edge_options.add_argument('--ignore-certificate-errors')
    edge_options.add_argument('--ignore-ssl-errors')
    edge_options.add_experimental_option('excludeSwitches', ['enable-logging'])
    edge_options.add_experimental_option("detach", True)
    driver = webdriver.Edge(options=edge_options)
    
    driver.get(MEDIX_LEGACY_URL)
    driver.execute_script(f"window.open('{BASE_URL}', '_blank');") 
    driver.switch_to.window(driver.window_handles[1])
    
    print("ACTION: Log in and navigate to a record.")
    WebDriverWait(driver, 600).until(EC.presence_of_element_located((By.CLASS_NAME, "patientNo")))
    
    sheet = connect_to_masterlist()
    last_refresh = time.time()

    while True:
        try:
            if time.time() - last_refresh > 900:
                sheet = connect_to_masterlist()
                last_refresh = time.time()

            # --- V2.7 SMART SCAN LOGIC ---
            # 1. Fetch only Column B (IDs) to find where the current work is
            # This is much faster than fetching all columns
            ids_full = sheet.col_values(2)
            
            # 2. Find the last row that actually has a Hospital ID typed in it
            true_last_id_row = 1
            for i in range(len(ids_full)-1, -1, -1):
                if ids_full[i].strip():
                    true_last_id_row = i + 1
                    break
            
            # 3. Create a 1,000 row window AROUND that last ID
            # This ensures we see new entries AND recent entries, ignoring the empty bottom
            scan_start = max(1, true_last_id_row - 950)
            scan_end = true_last_id_row + 50
            
            data_window = sheet.get(f"A{scan_start}:B{scan_end}", pad_values=True)
            
            # Heartbeat
            print(f"Scanning rows {scan_start} to {scan_end}... (Active Front: {true_last_id_row})", end="\r")

            for i in range(len(data_window)):
                row_num = scan_start + i
                name_val = data_window[i][0].strip() if len(data_window[i]) > 0 else ""
                id_val = data_window[i][1].strip() if len(data_window[i]) > 1 else ""

                if id_val and not name_val:
                    try:
                        web_id_raw = driver.find_element(By.CLASS_NAME, "patientNo").get_attribute("innerText").strip()
                        web_id_clean = web_id_raw.replace("#", "").lstrip("0")
                        
                        if web_id_clean == id_val.lstrip("0"):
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
                            
                            # Sequential block write
                            rows_to_write = [[full_name, int(id_val), "EMERGENCY", reg_date, item['item'], item['area'], encoder, today_str, "PENDING"] for item in bill_items]
                            
                            # Check if we are at the data front
                            if row_num >= true_last_id_row - 1:
                                sheet.update(values=rows_to_write, range_name=f"A{row_num}:I{row_num + len(rows_to_write) - 1}", value_input_option='USER_ENTERED')
                            else:
                                # Hole filling logic
                                sheet.update(values=[rows_to_write[0]], range_name=f"A{row_num}:I{row_num}", value_input_option='USER_ENTERED')
                                if len(rows_to_write) > 1:
                                    bottom = find_last_data_row_accurate(sheet)
                                    sheet.update(values=rows_to_write[1:], range_name=f"A{bottom+1}:I{bottom + len(rows_to_write) - 1}", value_input_option='USER_ENTERED')

                            print(f"\n✅ Synced: {full_name}")
                    except: pass
            
            time.sleep(3)
        except Exception as e:
            if "Token" in str(e): sheet = connect_to_sheets()
            time.sleep(5)

if __name__ == "__main__":
    run_bot()