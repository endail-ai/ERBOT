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
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
    client = gspread.authorize(creds)
    wb = client.open_by_url(SHEET_URL)
    return wb.worksheet("masterlist")

def find_last_data_row_accurate(sheet):
    """Accurately finds the last row containing text in Column A."""
    # We fetch the first column. This is fast in standalone workbooks.
    col_a = sheet.col_values(1)
    for i in range(len(col_a) - 1, -1, -1):
        if col_a[i].strip():
            return i + 1
    return 1

# ... [Keep get_billing_requirements_robust and is_bill_only_case functions same as V2.4] ...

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
                    time.sleep(0.5)
                rows = section.find_elements(By.CSS_SELECTOR, "tbody tr")
                for r in rows:
                    try:
                        cells = r.find_elements(By.TAG_NAME, "td")
                        if len(cells) < 5: continue
                        item_desc = cells[1].get_attribute("innerText").strip().upper()
                        credit_note_val = cells[4].get_attribute("innerText").strip().replace(",", "")
                        if float(credit_note_val) > 0: continue
                        if "XRAY" in header:
                            requirements.append({"item": item_desc, "area": "RADIOLOGY"})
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

def run_bot():
    edge_options = EdgeOptions()
    edge_options.add_argument('--ignore-certificate-errors')
    edge_options.add_experimental_option('excludeSwitches', ['enable-logging'])
    edge_options.add_experimental_option("detach", True)
    driver = webdriver.Edge(options=edge_options)
    
    driver.get(MEDIX_LEGACY_URL)
    driver.execute_script(f"window.open('{BASE_URL}', '_blank');") 
    driver.switch_to.window(driver.window_handles[1])
    
    print("ACTION: Log in and navigate to a record.")
    WebDriverWait(driver, 600).until(EC.presence_of_element_located((By.CLASS_NAME, "patientNo")))
    
    sheet = connect_to_masterlist()

    while True:
        try:
            # Fetch last 100 rows to keep it fast
            total_rows = sheet.row_count
            scan_start = max(1, total_rows - 100)
            data_window = sheet.get(f"A{scan_start}:B{total_rows}", pad_values=True)
            
            # Find the true data bottom locally to avoid the gap
            last_occupied_row = scan_start
            for i in range(len(data_window)-1, -1, -1):
                if data_window[i][0].strip():
                    last_occupied_row = scan_start + i
                    break

            for i in range(len(data_window)):
                row_num = scan_start + i
                name_val = data_window[i][0].strip() if len(data_window[i]) > 0 else ""
                id_val = data_window[i][1].strip() if len(data_window[i]) > 1 else ""

                if id_val and not name_val:
                    try:
                        web_id_raw = driver.find_element(By.CLASS_NAME, "patientNo").get_attribute("innerText").strip()
                        web_id_clean = web_id_raw.replace("#", "").lstrip("0")
                        
                        if web_id_clean == id_val.lstrip("0"):
                            print(f"Syncing {web_id_clean}...")
                            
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
                            
                            # --- IMPROVED WRITING LOGIC ---
                            # If row_num is at the end of the sheet, write all as one block
                            if row_num >= last_occupied_row:
                                all_rows_to_write = []
                                for item in bill_items:
                                    all_rows_to_write.append([full_name, int(id_val), "EMERGENCY", reg_date, item['item'], item['area'], encoder, today_str, "PENDING"])
                                
                                # Write everything starting from row_num
                                sheet.update(values=all_rows_to_write, 
                                             range_name=f"A{row_num}:I{row_num + len(all_rows_to_write) - 1}", 
                                             value_input_option='USER_ENTERED')
                            
                            # If row_num is a "hole" in the middle, fill it and append extras at the absolute bottom
                            else:
                                first = bill_items[0]
                                row1 = [full_name, int(id_val), "EMERGENCY", reg_date, first['item'], first['area'], encoder, today_str, "PENDING"]
                                sheet.update(values=[row1], range_name=f"A{row_num}:I{row_num}", value_input_option='USER_ENTERED')

                                if len(bill_items) > 1:
                                    extra_rows = [[full_name, int(id_val), "EMERGENCY", reg_date, x['item'], x['area'], encoder, today_str, "PENDING"] for x in bill_items[1:]]
                                    # Refresh bottom once
                                    true_bottom = find_last_data_row_accurate(sheet)
                                    sheet.update(values=extra_rows, range_name=f"A{true_bottom+1}:I{true_bottom + len(extra_rows)}", value_input_option='USER_ENTERED')

                            print(f"✅ Success: {full_name}")
                    except Exception as e: pass
            
            time.sleep(2)
        except Exception as e:
            if "Token" in str(e): sheet = connect_to_masterlist()
            time.sleep(5)

if __name__ == "__main__":
    run_bot()