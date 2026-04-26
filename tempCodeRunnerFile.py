from selenium import webdriver
from selenium.webdriver.common.by import By
import time
import csv

driver = webdriver.Chrome()

driver.get("https://www.flipkart.com/search?q=iphone+15")
time.sleep(5)

# Close login popup if appears
try:
    close_btn = driver.find_element(By.XPATH, "//button[contains(text(),'✕')]")
    close_btn.click()
except:
    pass

time.sleep(3)

names = driver.find_elements(By.CLASS_NAME, "_4rR01T")
prices = driver.find_elements(By.CLASS_NAME, "_30jeq3")
ratings = driver.find_elements(By.CLASS_NAME, "_3LWZlK")

data = []

for i in range(len(names)):
    name = names[i].text
    price = prices[i].text if i < len(prices) else "N/A"
    rating = ratings[i].text if i < len(ratings) else "N/A"
    
    data.append([name, price, rating])

# Save CSV
with open("mobiles.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(["Name", "Price", "Rating"])
    writer.writerows(data)

print("Done!")
driver.quit()