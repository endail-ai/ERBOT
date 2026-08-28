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
from datetime import datetime

# --- CONFIGURATION ---
SHEET_URL = "https://docs.google.com/spreadsheets/d/1xEdhn2d7ju1BzdQaYwvNfEKX1kZ2Da-TJZaMWZIAe-I/edit"
BASE_URL = "https://medixhms.com/Live/MedixV2/" 
MEDIX_LEGACY_URL = "https://medixhms.com/LIVE/MedixHMS/"
SEARCH_URL = "https://medixhms.com/LIVE/MedixV2/#/MedixV2/billing/patient/list"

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

def search_and_open_patient(driver, patient_id, txn_number):
    try:
        print(f"\n🔄 Resetting view to Search Page...")
        # Force navigation to the search page
        driver.get(SEARCH_URL)
        time.sleep(2) # Give Angular a moment to render the DOM
        
        # 1. Fill Patient ID
        patient_input = WebDriverWait(driver, 15).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "input[formcontrolname='patientNo']"))
        )
        patient_input.clear()
        patient_input.send_keys(str(patient_id))

        # 2. Fill Transaction Number
        txn_input = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "input[formcontrolname='transactionNo']"))
        )
        txn_input.clear()
        txn_input.send_keys(str(txn_number))
        
        print(f"🔍 Searching for ID: {patient_id} | TXN: {txn_number}...")
        time.sleep(0.5)

        # 3. Click the explicit SEARCH button you provided
        search_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//span[text()='SEARCH']"))
        )
        driver.execute_script("arguments[0].click();", search_btn)
        
        # 4. Wait for the search result link and click it
        result_link = WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "td.links.clickable-text.patient-name"))
        )
        driver.execute_script("arguments[0].click();", result_link)
        
        # Wait for the actual patient record page to load (indicated by fullName appearing)
        WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.CLASS_NAME, "fullName"))
        )
        time.sleep(1) 
        return True
        
    except Exception as e:
        print(f"❌ Search failed for {patient_id} (TXN: {txn_number}). Error: {e}")
        return False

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
                    WebDriverWait(driver, 5).until(lambda d: len(section.find_elements(By.CSS_SELECTOR, "tbody tr")) > 0)
                
                rows = section.find_elements(By.CSS_SELECTOR, "tbody tr")
                for r in rows:
                    try:
                        cells = r.find_elements(By.TAG_NAME, "td")
                        if len(cells) < 5: continue
                        item_desc = cells[1].get_attribute("innerText").strip().upper()
                        cn_val = cells[4].get_attribute("innerText").strip().replace(",", "")
                        if float(cn_val) > 0: continue
                        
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
            time.sleep(0.5) 
            
        driver.execute_script("arguments[0].click();", [t for t in tabs if "BILLING" in t.get_attribute("innerText").upper()][0])
        return "SELECT" in cat_text or not cat_text
    except: return True

def find_last_data_row_accurate(sheet):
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
    
    print("\n=======================================================")
    print("ACTION: Please log in to Medix.")
    print("Once logged in, manually navigate to the Patient Search Page.")
    print("Waiting for you to reach the search page...")
    print("=======================================================\n")
    
    # Wait continuously until the user is actually on the search page URL
    while True:
        try:
            if SEARCH_URL in driver.current_url:
                break
        except: pass
        time.sleep(2)
        
    print("✅ Search page detected! Connecting to Google Sheets...")
    sheet = connect_to_masterlist()
    
    print("✅ Bot fully initialized and listening for new entries!")

    while True:
        try:
            # We fetch exactly Columns A to C
            all_data = sheet.get("A:C")
            
            # Check the bottom 20 rows of your current sheet
            start_idx = max(0, len(all_data) - 20)
            
            print(f"Monitoring bottom of sheet (Rows {start_idx + 1} to {len(all_data)})...", end="\r")
            
            for i in range(start_idx, len(all_data)):
                row_num = i + 1
                row_data = all_data[i]
                
                # Failsafe: if the list has fewer than 3 items, add blank spaces so Python doesn't throw an IndexError
                while len(row_data) < 3:
                    row_data.append("")
                
                name_val = row_data[0].strip()
                id_val = row_data[1].strip()
                txn_val = row_data[2].strip()

                # TRIGGER: A missing Name, but present ID and TXN
                if id_val and txn_val and not name_val:
                    print(f"\n⚡ TRIGGER ACTIVATED on Row {row_num} (ID: {id_val})")
                    
                    success = search_and_open_patient(driver, id_val, txn_val)
                    if not success:
                        sheet.update_cell(row_num, 1, "RECORD NOT FOUND")
                        break 

                    try:
                        web_id_raw = driver.find_element(By.CLASS_NAME, "patientNo").get_attribute("innerText").strip()
                        web_id_clean = web_id_raw.replace("#", "").lstrip("0")
                        
                        if web_id_clean == id_val.lstrip("0"):
                            if is_bill_only_case(driver):
                                sheet.update_cell(row_num, 1, "BILL ONLY - SKIPPED")
                                break

                            full_name = driver.find_element(By.CLASS_NAME, "fullName").get_attribute("innerText").strip()
                            encoder = driver.find_element(By.XPATH, "//p[contains(text(), 'WELCOME')]").get_attribute("innerText").replace("WELCOME, ", "").split(",")[0].strip()
                            
                            try: dch_web = driver.find_element(By.CLASS_NAME, "dischargeDateTime").get_attribute("innerText").strip()
                            except: dch_web = ""
                            reg_date = dch_web.split(" ")[0] if dch_web else "NOT DISCHARGED"

                            bill_items = get_billing_requirements_robust(driver)
                            if not bill_items:
                                sheet.update_cell(row_num, 1, f"{full_name} (NO RAD/DIAG)")
                                break

                            today_str = datetime.now().strftime("%m/%d/%Y")
                            rows_to_write = [[full_name, int(id_val), txn_val, "EMERGENCY", reg_date, item['item'], item['area'], encoder, today_str, "PENDING"] for item in bill_items]
                            
                            sheet.update(values=[rows_to_write[0]], range_name=f"A{row_num}:J{row_num}", value_input_option='USER_ENTERED')
                            if len(rows_to_write) > 1:
                                bottom = find_last_data_row_accurate(sheet)
                                sheet.update(values=rows_to_write[1:], range_name=f"A{bottom+1}:J{bottom + len(rows_to_write) - 1}", value_input_option='USER_ENTERED')

                            print(f"✅ Successfully Synced: {full_name}")
                            break 

                    except Exception as e: 
                        print(f"\nExtraction Error on {id_val}: {e}")
                        break
            
            time.sleep(3)
        except Exception as e:
            if "Token" in str(e) or "Refresh" in str(e): 
                print("\nReconnecting to Google Sheets...")
                sheet = connect_to_masterlist()
            time.sleep(5)

if __name__ == "__main__":
    run_bot()