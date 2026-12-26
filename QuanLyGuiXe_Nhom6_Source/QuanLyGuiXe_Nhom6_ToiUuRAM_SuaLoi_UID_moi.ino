#include <Wire.h>
#include <SPI.h>
#include <MFRC522.h>
#include <RTClib.h>
#include <LiquidCrystal_I2C.h>
#include <EEPROM.h>
#include <Servo.h>
#include <string.h>

// HE THONG QUAN LY GUI XE TU DONG - NHOM 6
// Arduino Uno + RC522 + LCD I2C + DS3231 + 2 cam0 bien IR
// Hai servo dieu khien barie vao va barie ra.

#define BTN_UP       2
#define BTN_DOWN     3
#define BTN_OK       4
#define BTN_BACK     5
#define IR_IN        6
#define IR_OUT       7
#define SERVO_ENTRY_PIN A2
#define SERVO_EXIT_PIN  A3
#define LED_GREEN    8
#define RFID_RST     9
#define RFID_SS      10
#define LED_RED      A0
#define BUZZER       A1

#define MAX_CARDS 20
#define MAX_PARKING_SLOTS 20
#define LCD_ADDRESS 0x27
#define TRANSACTION_TIMEOUT 15000UL
#define IR_DEBOUNCE_MS 50UL
#define RFID_REARM_MS 700UL
#define IR_ACTIVE_LEVEL LOW

LiquidCrystal_I2C lcd(LCD_ADDRESS, 20, 4);
MFRC522 rfid(RFID_SS, RFID_RST);
RTC_DS3231 rtc;
Servo entryBarrier;
Servo exitBarrier;
const byte BARRIER_CLOSED_ANGLE = 0;
const byte BARRIER_OPEN_ANGLE = 90;

// Du lieu the duoc doc truc tiep tu EEPROM, khong giu ca 20 the trong RAM.
struct __attribute__((packed)) CardData {
  char uid[21];
  uint8_t isParking;
  uint32_t entryTimestamp;
  uint32_t exitTimestamp;
};

struct __attribute__((packed)) EepromHeader {
  uint16_t magic;
  uint8_t version;
  uint8_t cardCount;
  uint16_t currentVehicles;
  uint16_t totalEntries;
  uint16_t totalExits;
  uint32_t dayKey;
  uint16_t dayEntries;
  uint16_t dayExits;
  uint16_t monthKey;
  uint16_t monthEntries;
  uint16_t monthExits;
};

struct __attribute__((packed)) YearStats {
  uint16_t magic;
  uint16_t year;
  uint16_t entries;
  uint16_t exits;
};

const uint16_t EEPROM_MAGIC = 0x6A35;
const uint8_t EEPROM_VERSION = 3;
const int EEPROM_HEADER_SIZE = sizeof(EepromHeader);
const int EEPROM_RECORD_SIZE = sizeof(CardData);

uint8_t cardCount = 0;
uint16_t currentVehicles = 0;
uint16_t totalEntries = 0;
uint16_t totalExits = 0;
uint32_t dayKey = 0;
uint16_t dayEntries = 0;
uint16_t dayExits = 0;
uint16_t monthKey = 0;
uint16_t monthEntries = 0;
uint16_t monthExits = 0;
uint16_t yearKey = 0;
uint16_t yearEntries = 0;
uint16_t yearExits = 0;
const uint16_t YEAR_STATS_MAGIC = 0x59A7;
const int YEAR_STATS_ADDRESS = EEPROM_HEADER_SIZE + MAX_CARDS * EEPROM_RECORD_SIZE;

// Lich su cac luot da lay xe, luu vong sau vung thong ke nam.
const byte HISTORY_CAPACITY = 20;
const uint16_t HISTORY_MAGIC = 0x4871;
struct __attribute__((packed)) HistoryHeader {
  uint16_t magic;
  uint8_t count;
  uint8_t next;
};
struct __attribute__((packed)) HistoryRecord {
  uint8_t cardIndex;
  uint32_t entryTimestamp;
  uint32_t exitTimestamp;
};
const int HISTORY_ADDRESS = YEAR_STATS_ADDRESS + sizeof(YearStats);
const int HISTORY_RECORDS_ADDRESS = HISTORY_ADDRESS + sizeof(HistoryHeader);
static_assert(HISTORY_RECORDS_ADDRESS + HISTORY_CAPACITY * sizeof(HistoryRecord) <= 1024,
              "History exceeds Arduino Uno EEPROM");
byte historyCount = 0;
byte historyNext = 0;
byte historyPage = 0;

enum Screen { MAIN_MENU, PARKING_SCREEN, GROUP_SCREEN, STATISTICS_SCREEN, HISTORY_SCREEN,
              EXIT_SCREEN };
Screen currentScreen = MAIN_MENU;
const char *menuItems[] = {
  "GUI XE VA LAY XE", "THONG TIN NHOM", "THONG KE", "LICH SU GUI XE", "THOAT"
};
const byte MENU_ITEM_COUNT = 5;
byte menuIndex = 0;
byte groupPage = 0;
byte statisticsPage = 0;

enum Action { ACTION_NONE, ACTION_ENTRY, ACTION_EXIT };
Action pendingAction = ACTION_NONE;
int8_t pendingCardIndex = -1;
char pendingUID[21] = "";
unsigned long pendingStartedAt = 0;

bool rfidArmed = true;
unsigned long lastCardSeenAt = 0;

struct SensorState {
  byte pin;
  byte rawState;
  byte stableState;
  unsigned long lastChangeAt;
};
SensorState sensorIn = {IR_IN, HIGH, HIGH, 0};
SensorState sensorOut = {IR_OUT, HIGH, HIGH, 0};

void showMainMenu();
void showParkingScreen();
void showGroupScreen();
void showStatisticsScreen();
void showHistoryScreen();
void loadHistory();
void appendHistory(byte cardIndex, uint32_t entryTime, uint32_t exitTime);
void sendCameraEvent(bool entry, const char *uid, uint32_t timestamp);
void processButtons();
void processRFID();
void processTransaction();
void handleCardScan(const char *uid);
void confirmEntry();
void confirmExit();
void cancelTransaction(const char *message);
void successSignal();
void closeBarriers();
void openBarrierFor(Action action);
void errorSignal();
void loadData();
void saveHeader();
void syncPeriodCounters(const DateTime &now);
void loadYearStats(uint16_t currentYear);
void resetYearStats(uint16_t currentYear);
void saveYearStats();
void readCard(byte index, CardData &card);
void saveCard(byte index, const CardData &card);
int findCard(const char *uid);
int findReusableCardSlot();
void detachHistoryFromCard(byte cardIndex);
bool sensorTriggered(SensorState &sensor);
void printLine(byte row, const char *text);
void printLine(byte row, const __FlashStringHelper *text);
bool buttonPressed(byte pin);

// EEPROM: header 24 byte + 20 the x 30 byte = 624 byte.
int cardAddress(byte index) {
  return EEPROM_HEADER_SIZE + (int)index * EEPROM_RECORD_SIZE;
}

void readCard(byte index, CardData &card) {
  EEPROM.get(cardAddress(index), card);
  card.uid[20] = '\0';
  if (card.isParking > 1) card.isParking = 0;
}

void saveCard(byte index, const CardData &card) {
  EEPROM.put(cardAddress(index), card);
}

void saveHistoryHeader() {
  HistoryHeader header = {HISTORY_MAGIC, historyCount, historyNext};
  EEPROM.put(HISTORY_ADDRESS, header);
}

void loadHistory() {
  HistoryHeader header;
  EEPROM.get(HISTORY_ADDRESS, header);
  if (header.magic == HISTORY_MAGIC && header.count <= HISTORY_CAPACITY &&
      header.next < HISTORY_CAPACITY) {
    historyCount = header.count;
    historyNext = header.next;
  } else {
    historyCount = historyNext = 0;
    saveHistoryHeader();
  }
}

int findReusableCardSlot() {
  CardData card;
  for (byte i = 0; i < cardCount; i++) {
    readCard(i, card);
    if (card.isParking == 0) return i;
  }
  return -1;
}

// Giu thoi gian cua luot cu, bo lien ket UID truoc khi ghi de slot the.
void detachHistoryFromCard(byte cardIndex) {
  for (byte i = 0; i < HISTORY_CAPACITY; i++) {
    int address = HISTORY_RECORDS_ADDRESS + (int)i * sizeof(HistoryRecord);
    if (EEPROM.read(address) == cardIndex) EEPROM.update(address, 0xFF);
  }
}

void appendHistory(byte cardIndex, uint32_t entryTime, uint32_t exitTime) {
  HistoryRecord record = {cardIndex, entryTime, exitTime};
  EEPROM.put(HISTORY_RECORDS_ADDRESS + (int)historyNext * sizeof(HistoryRecord), record);
  historyNext = (historyNext + 1) % HISTORY_CAPACITY;
  if (historyCount < HISTORY_CAPACITY) historyCount++;
  saveHistoryHeader();
}

void sendCameraEvent(bool entry, const char *uid, uint32_t timestamp) {
  Serial.print(F("CAM,"));
  Serial.print(entry ? F("ENTRY,") : F("EXIT,"));
  Serial.print(uid);
  Serial.print(',');
  Serial.println(timestamp);
}

void saveHeader() {
  EepromHeader header;
  header.magic = EEPROM_MAGIC;
  header.version = EEPROM_VERSION;
  header.cardCount = cardCount;
  header.currentVehicles = currentVehicles;
  header.totalEntries = totalEntries;
  header.totalExits = totalExits;
  header.dayKey = dayKey;
  header.dayEntries = dayEntries;
  header.dayExits = dayExits;
  header.monthKey = monthKey;
  header.monthEntries = monthEntries;
  header.monthExits = monthExits;
  EEPROM.put(0, header);
}

uint32_t makeDayKey(const DateTime &now) {
  return (uint32_t)now.year() * 10000UL + (uint32_t)now.month() * 100UL + now.day();
}

uint16_t makeMonthKey(const DateTime &now) {
  return (uint16_t)(now.year() * 12 + now.month());
}

void saveYearStats() {
  YearStats stats = { YEAR_STATS_MAGIC, yearKey, yearEntries, yearExits };
  EEPROM.put(YEAR_STATS_ADDRESS, stats);
}

void resetYearStats(uint16_t currentYear) {
  yearKey = currentYear;
  yearEntries = yearExits = 0;
  saveYearStats();
}

void loadYearStats(uint16_t currentYear) {
  YearStats stats;
  EEPROM.get(YEAR_STATS_ADDRESS, stats);
  if (stats.magic == YEAR_STATS_MAGIC && stats.year == currentYear) {
    yearKey = stats.year;
    yearEntries = stats.entries;
    yearExits = stats.exits;
  } else {
    resetYearStats(currentYear);
  }
}

void syncPeriodCounters(const DateTime &now) {
  uint32_t today = makeDayKey(now);
  uint16_t thisMonth = makeMonthKey(now);
  uint16_t thisYear = now.year();
  bool changed = false;
  if (dayKey != today) {
    dayKey = today;
    dayEntries = dayExits = 0;
    changed = true;
  }
  if (monthKey != thisMonth) {
    monthKey = thisMonth;
    monthEntries = monthExits = 0;
    changed = true;
  }
  if (yearKey != thisYear) resetYearStats(thisYear);
  if (changed) saveHeader();
}

void loadData() {
  EepromHeader header;
  EEPROM.get(0, header);

  if (header.magic == EEPROM_MAGIC && header.version == 2 && header.cardCount <= MAX_CARDS) {
    // Migrate the previous 10-byte header layout while preserving saved cards.
    uint8_t oldCount = header.cardCount;
    uint16_t oldEntries = header.totalEntries;
    uint16_t oldExits = header.totalExits;
    CardData oldCard;
    for (int8_t i = (int8_t)oldCount - 1; i >= 0; i--) {
      EEPROM.get(10 + (int)i * EEPROM_RECORD_SIZE, oldCard);
      EEPROM.put(EEPROM_HEADER_SIZE + (int)i * EEPROM_RECORD_SIZE, oldCard);
    }
    cardCount = oldCount;
    totalEntries = oldEntries;
    totalExits = oldExits;
    currentVehicles = 0;
    CardData migrated;
    for (byte i = 0; i < cardCount; i++) {
      readCard(i, migrated);
      if (migrated.uid[0] != '\0' && migrated.isParking == 1) currentVehicles++;
    }
    dayKey = makeDayKey(rtc.now());
    monthKey = makeMonthKey(rtc.now());
    dayEntries = dayExits = monthEntries = monthExits = 0;
    resetYearStats(rtc.now().year());
    saveHeader();
    return;
  }

  if (header.magic != EEPROM_MAGIC || header.version != EEPROM_VERSION || header.cardCount > MAX_CARDS) {
    cardCount = 0;
    currentVehicles = totalEntries = totalExits = 0;
    dayKey = makeDayKey(rtc.now());
    monthKey = makeMonthKey(rtc.now());
    dayEntries = dayExits = monthEntries = monthExits = 0;
    resetYearStats(rtc.now().year());
    saveHeader();
    return;
  }

  cardCount = header.cardCount;
  totalEntries = header.totalEntries;
  totalExits = header.totalExits;
  dayKey = header.dayKey;
  dayEntries = header.dayEntries;
  dayExits = header.dayExits;
  monthKey = header.monthKey;
  monthEntries = header.monthEntries;
  monthExits = header.monthExits;
  currentVehicles = 0;

  CardData card;
  for (byte i = 0; i < cardCount; i++) {
    readCard(i, card);
    if (card.uid[0] != '\0' && card.isParking == 1) currentVehicles++;
  }
  loadYearStats(rtc.now().year());
  syncPeriodCounters(rtc.now());
  saveHeader();
}

int findCard(const char *uid) {
  CardData card;
  for (byte i = 0; i < cardCount; i++) {
    readCard(i, card);
    if (strcmp(card.uid, uid) == 0) return i;
  }
  return -1;
}

void setup() {
  Serial.begin(9600);
  pinMode(BTN_UP, INPUT_PULLUP);
  pinMode(BTN_DOWN, INPUT_PULLUP);
  pinMode(BTN_OK, INPUT_PULLUP);
  pinMode(BTN_BACK, INPUT_PULLUP);

  // Neu module IR co ngo ra open-collector, INPUT_PULLUP phu hop.
  pinMode(IR_IN, INPUT_PULLUP);
  pinMode(IR_OUT, INPUT_PULLUP);

  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_RED, OUTPUT);
  pinMode(BUZZER, OUTPUT);
  entryBarrier.attach(SERVO_ENTRY_PIN);
  exitBarrier.attach(SERVO_EXIT_PIN);
  closeBarriers();
  digitalWrite(LED_GREEN, LOW);
  digitalWrite(LED_RED, LOW);
  digitalWrite(BUZZER, LOW);

  sensorIn.rawState = sensorIn.stableState = digitalRead(IR_IN);
  sensorOut.rawState = sensorOut.stableState = digitalRead(IR_OUT);

  Wire.begin();
  lcd.begin();
  lcd.backlight();

  SPI.begin();
  rfid.PCD_Init();

  if (!rtc.begin()) {
    lcd.clear();
    printLine(0, F("LOI RTC DS3231!"));
    printLine(1, F("Kiem tra ket noi"));
    while (true) {
      digitalWrite(LED_RED, !digitalRead(LED_RED));
      delay(300);
    }
  }
  if (rtc.lostPower()) rtc.adjust(DateTime(F(__DATE__), F(__TIME__)));

  loadData();
  loadHistory();
  lcd.clear();
  printLine(0, F("HE THONG GUI XE"));
  printLine(1, F("NHOM 6"));
  printLine(2, F("Dang khoi dong..."));
  delay(1000);
  showMainMenu();
}

void loop() {
  processButtons();
  if (currentScreen == PARKING_SCREEN) {
    processRFID();
    processTransaction();
  }
}

void printLine(byte row, const char *text) {
  lcd.setCursor(0, row);
  byte i = 0;
  while (text[i] != '\0' && i < 20) lcd.print(text[i++]);
  while (i < 20) { lcd.print(' '); i++; }
}

void printLine(byte row, const __FlashStringHelper *text) {
  const char *source = reinterpret_cast<const char *>(text);
  lcd.setCursor(0, row);
  byte i = 0;
  while (i < 20) {
    char character = (char)pgm_read_byte(source + i);
    if (character == '\0') break;
    lcd.print(character);
    i++;
  }
  while (i < 20) { lcd.print(' '); i++; }
}

void showMainMenu() {
  currentScreen = MAIN_MENU;
  lcd.clear();
  printLine(0, F("MENU CHINH"));
  for (byte i = 0; i < 3; i++) {
    byte item = (menuIndex + i) % MENU_ITEM_COUNT;
    lcd.setCursor(0, i + 1);
    lcd.print(item == menuIndex ? ">" : " ");
    lcd.print(menuItems[item]);
  }
}

void showParkingScreen() {
  currentScreen = PARKING_SCREEN;
  printLine(0, F("GUI XE VA LAY XE"));
  printLine(1, F("Moi quet the RFID"));
  printLine(2, F("Cho cam bien xe..."));
  printLine(3, F("BACK: Quay lai"));
}

void showGroupScreen() {
  currentScreen = GROUP_SCREEN;
  lcd.clear();
  if (groupPage == 0) {
    printLine(0, F("DE TAI: QUAN LY XE"));
    printLine(1, F("GUI XE RA VAO TU DONG"));
    printLine(2, F("THANH VIEN: NHOM 6"));
    printLine(3, F("UP/DOWN: Xem them"));
  } else if (groupPage == 1) {
    printLine(0, F("NHOM 6 - THANH VIEN"));
    printLine(1, F("1. Dang Tuan Long"));
    printLine(2, F("2. Le Viet Anh"));
    printLine(3, F("3. Nguyen The Khang"));
  } else if (groupPage == 2) {
    printLine(0, F("NHOM 6 - THANH VIEN"));
    printLine(1, F("4. Phan Hoang Minh"));
    printLine(2, F("5. Nguyen Manh Ha"));
    printLine(3, F("UP/DOWN: Trang"));
  } else if (groupPage == 3) {
    printLine(0, F("GIANG VIEN HUONG DAN"));
    printLine(1, F("Khuat Thi Ngoc Anh"));
    printLine(2, F("Nhom 6"));
    printLine(3, F("UP/DOWN: Trang"));
  } else {
    printLine(0, F("LOAI THE GUI XE"));
    printLine(1, F("BLUE: THEO LUOT"));
    printLine(2, F("WHITE 1: THEO NGAY"));
    printLine(3, F("WHITE 2: THEO THANG"));
  }
}

void showStatisticsScreen() {
  currentScreen = STATISTICS_SCREEN;
  lcd.clear();
  DateTime now = rtc.now();
  syncPeriodCounters(now);
  char line[21];
  if (statisticsPage == 0) {
    printLine(0, F("THONG KE - TONG LUOT"));
    snprintf(line, sizeof(line), "Xe trong bai: %u", currentVehicles);
    printLine(1, line);
    snprintf(line, sizeof(line), "Vao:%u Ra:%u", totalEntries, totalExits);
    printLine(2, line);
  } else if (statisticsPage == 1) {
    printLine(0, F("THONG KE HOM NAY"));
    snprintf(line, sizeof(line), "Ngay %02u/%02u/%04u", now.day(), now.month(), now.year());
    printLine(1, line);
    snprintf(line, sizeof(line), "Vao:%u Ra:%u", dayEntries, dayExits);
    printLine(2, line);
  } else if (statisticsPage == 2) {
    printLine(0, F("THONG KE THANG NAY"));
    snprintf(line, sizeof(line), "Thang %02u/%04u", now.month(), now.year());
    printLine(1, line);
    snprintf(line, sizeof(line), "Vao:%u Ra:%u", monthEntries, monthExits);
    printLine(2, line);
  } else {
    printLine(0, F("THONG KE NAM"));
    snprintf(line, sizeof(line), "Nam: %04u", now.year());
    printLine(1, line);
    snprintf(line, sizeof(line), "Vao:%u Ra:%u", yearEntries, yearExits);
    printLine(2, line);
  }
  printLine(3, F("UP/DOWN: Doi trang"));
}

void formatHistoryTime(char *line, char prefix, uint32_t timestamp) {
  DateTime time(timestamp);
  snprintf(line, 21, "%c %02u/%02u/%02u %02u:%02u", prefix, time.day(),
           time.month(), time.year() % 100, time.hour(), time.minute());
}

// Nhan hien thi trong lich su. Chi dung de phan loai bao cao LCD.
const char *historyCategoryLabel(const char *uid) {
  if (strcmp(uid, "A7FF5277") == 0) return "LUOT";
  if (strcmp(uid, "6982010E") == 0) return "NGAY";
  if (strcmp(uid, "F73F0012") == 0) return "THANG";
  return "CHUA GAN";
}

// Chi cap nhat noi dung LCD, khong thay doi trang thai giao dich.
void printUidCategory(byte row, const char *uid) {
  const char *label = historyCategoryLabel(uid);
  if (strcmp(label, "CHUA GAN") == 0) {
    printLine(row, F("CHUA GAN LOAI"));
    return;
  }
  char line[21];
  snprintf(line, sizeof(line), "GUI THEO %s", label);
  printLine(row, line);
}

void showHistoryScreen() {
  currentScreen = HISTORY_SCREEN;
  lcd.clear();
  if (historyCount == 0) {
    printLine(0, F("LICH SU GUI XE"));
    printLine(1, F("Chua co giao dich"));
    printLine(3, F("BACK: Ve menu"));
    return;
  }
  byte slot = (historyNext + HISTORY_CAPACITY - 1 - historyPage) % HISTORY_CAPACITY;
  HistoryRecord record;
  EEPROM.get(HISTORY_RECORDS_ADDRESS + (int)slot * sizeof(HistoryRecord), record);
  char line[21];
  const char *label = "CHUA GAN";
  if (record.cardIndex < cardCount) {
    CardData card;
    readCard(record.cardIndex, card);
    label = historyCategoryLabel(card.uid);
  }
  snprintf(line, sizeof(line), "LS %u/%u %s", historyPage + 1, historyCount, label);
  printLine(0, line);
  if (record.cardIndex < cardCount) {
    CardData card;
    readCard(record.cardIndex, card);
    printLine(1, card.uid);
  } else {
    printLine(1, F("Khong tim thay the"));
  }
  formatHistoryTime(line, 'V', record.entryTimestamp);
  printLine(2, line);
  formatHistoryTime(line, 'R', record.exitTimestamp);
  printLine(3, line);
}

bool buttonPressed(byte pin) {
  if (digitalRead(pin) == LOW) {
    delay(25);
    if (digitalRead(pin) == LOW) {
      while (digitalRead(pin) == LOW) delay(5);
      return true;
    }
  }
  return false;
}

void processButtons() {
  if (currentScreen == MAIN_MENU) {
    if (buttonPressed(BTN_UP)) {
      menuIndex = (menuIndex + MENU_ITEM_COUNT - 1) % MENU_ITEM_COUNT;
      showMainMenu();
    } else if (buttonPressed(BTN_DOWN)) {
      menuIndex = (menuIndex + 1) % MENU_ITEM_COUNT;
      showMainMenu();
    } else if (buttonPressed(BTN_OK)) {
      if (menuIndex == 0) showParkingScreen();
      else if (menuIndex == 1) { groupPage = 0; showGroupScreen(); }
      else if (menuIndex == 2) { statisticsPage = 0; showStatisticsScreen(); }
      else if (menuIndex == 3) { historyPage = 0; showHistoryScreen(); }
      else {
        currentScreen = EXIT_SCREEN;
        lcd.clear();
        printLine(1, F("DA THOAT UNG DUNG"));
        printLine(2, F("Co the tat nguon"));
      }
    }
  } else if (currentScreen == PARKING_SCREEN) {
    if (buttonPressed(BTN_BACK)) {
      if (pendingAction != ACTION_NONE) cancelTransaction("Da huy giao dich");
      showMainMenu();
    }
  } else if (currentScreen == GROUP_SCREEN) {
    if (buttonPressed(BTN_UP)) { groupPage = (groupPage + 4) % 5; showGroupScreen(); }
    else if (buttonPressed(BTN_DOWN)) { groupPage = (groupPage + 1) % 5; showGroupScreen(); }
    else if (buttonPressed(BTN_BACK)) showMainMenu();
  } else if (currentScreen == STATISTICS_SCREEN) {
    if (buttonPressed(BTN_UP)) { statisticsPage = (statisticsPage + 3) % 4; showStatisticsScreen(); }
    else if (buttonPressed(BTN_DOWN)) { statisticsPage = (statisticsPage + 1) % 4; showStatisticsScreen(); }
    else if (buttonPressed(BTN_BACK)) showMainMenu();
  } else if (currentScreen == HISTORY_SCREEN) {
    if (buttonPressed(BTN_UP) && historyCount > 0) {
      historyPage = (historyPage + historyCount - 1) % historyCount;
      showHistoryScreen();
    } else if (buttonPressed(BTN_DOWN) && historyCount > 0) {
      historyPage = (historyPage + 1) % historyCount;
      showHistoryScreen();
    } else if (buttonPressed(BTN_BACK)) showMainMenu();
  } else if (currentScreen == EXIT_SCREEN) {
    if (buttonPressed(BTN_BACK)) showMainMenu();
  }
}

void processRFID() {
  if (!rfid.PICC_IsNewCardPresent()) {
    if (!rfidArmed && millis() - lastCardSeenAt >= RFID_REARM_MS) rfidArmed = true;
    return;
  }
  lastCardSeenAt = millis();
  if (!rfidArmed || !rfid.PICC_ReadCardSerial()) return;

  char uid[21];
  byte pos = 0;
  const char hexChars[] = "0123456789ABCDEF";
  for (byte i = 0; i < rfid.uid.size && pos < 20; i++) {
    byte value = rfid.uid.uidByte[i];
    if (pos <= 18) {
      uid[pos++] = hexChars[(value >> 4) & 0x0F];
      uid[pos++] = hexChars[value & 0x0F];
    }
  }
  uid[pos] = '\0';
  rfidArmed = false;
  handleCardScan(uid);
  rfid.PICC_HaltA();
  rfid.PCD_StopCrypto1();
}

void handleCardScan(const char *uid) {
  if (pendingAction != ACTION_NONE) {
    printLine(1, F("Dang cho xe qua!"));
    errorSignal();
    return;
  }
  int index = findCard(uid);
  CardData card;
  if (index >= 0) readCard(index, card);
  bool entering = index < 0 || card.isParking == 0;
  if (entering && currentVehicles >= MAX_PARKING_SLOTS) {
    printLine(1, F("BAI XE DA DAY!"));
    printLine(2, F("20/20 cho trong bai"));
    errorSignal();
    return;
  }
  if (index < 0 && cardCount >= MAX_CARDS && findReusableCardSlot() < 0) {
    printLine(1, F("Bo nho the da day"));
    printLine(2, F("Khong mo barie vao"));
    errorSignal();
    return;
  }
  strncpy(pendingUID, uid, sizeof(pendingUID) - 1);
  pendingUID[sizeof(pendingUID) - 1] = '\0';
  pendingCardIndex = index;

  if (!entering) {
    pendingAction = ACTION_EXIT;
    printLine(1, F("The hop le: LAY XE"));
    printLine(2, F("Dua xe qua IR OUT"));
  } else {
    pendingAction = ACTION_ENTRY;
    printLine(1, F("The hop le: GUI XE"));
    printLine(2, F("Dua xe qua IR IN"));
  }
  pendingStartedAt = millis();
  openBarrierFor(pendingAction);
  printUidCategory(0, uid);
  printLine(3, F("Loai gui co dinh"));
  tone(BUZZER, 1200, 100);
}

bool sensorTriggered(SensorState &sensor) {
  byte reading = digitalRead(sensor.pin);
  if (reading != sensor.rawState) {
    sensor.rawState = reading;
    sensor.lastChangeAt = millis();
  }
  if (millis() - sensor.lastChangeAt >= IR_DEBOUNCE_MS &&
      sensor.stableState != sensor.rawState) {
    sensor.stableState = sensor.rawState;
    if (sensor.stableState == IR_ACTIVE_LEVEL) return true;
  }
  return false;
}

void closeBarriers() {
  entryBarrier.write(BARRIER_CLOSED_ANGLE);
  exitBarrier.write(BARRIER_CLOSED_ANGLE);
}

void openBarrierFor(Action action) {
  closeBarriers();
  if (action == ACTION_ENTRY) entryBarrier.write(BARRIER_OPEN_ANGLE);
  else if (action == ACTION_EXIT) exitBarrier.write(BARRIER_OPEN_ANGLE);
}

void processTransaction() {
  if (pendingAction == ACTION_NONE) return;
  if (millis() - pendingStartedAt >= TRANSACTION_TIMEOUT) {
    cancelTransaction("Het thoi gian cho");
    return;
  }
  if (pendingAction == ACTION_ENTRY && sensorTriggered(sensorIn)) confirmEntry();
  else if (pendingAction == ACTION_EXIT && sensorTriggered(sensorOut)) confirmExit();
}

void confirmEntry() {
  closeBarriers();
  if (currentVehicles >= MAX_PARKING_SLOTS) {
    cancelTransaction("BAI XE DA DAY!");
    return;
  }
  int index = pendingCardIndex;
  bool reusing = false;
  if (index < 0) {
    if (cardCount < MAX_CARDS) {
      index = cardCount;
    } else {
      index = findReusableCardSlot();
      if (index < 0) {
        cancelTransaction("Bo nho the da day");
        return;
      }
      reusing = true;
    }
  }

  CardData card;
  if (index < cardCount && !reusing) {
    readCard(index, card);
    if (card.isParking != 0) {
      cancelTransaction("The dang trong bai");
      return;
    }
  } else {
    memset(&card, 0, sizeof(card));
  }
  if (reusing) detachHistoryFromCard((byte)index);
  strncpy(card.uid, pendingUID, sizeof(card.uid) - 1);
  card.uid[20] = '\0';
  card.isParking = 1;
  DateTime now = rtc.now();
  syncPeriodCounters(now);
  card.entryTimestamp = now.unixtime();
  card.exitTimestamp = 0;
  saveCard((byte)index, card);

  if (index == cardCount) cardCount++;
  currentVehicles++;
  totalEntries++;
  dayEntries++;
  monthEntries++;
  yearEntries++;
  saveYearStats();
  saveHeader();

  sendCameraEvent(true, card.uid, card.entryTimestamp);

  pendingAction = ACTION_NONE;
  pendingCardIndex = -1;
  pendingUID[0] = '\0';
  printLine(1, F("GUI XE THANH CONG!"));
  printUidCategory(2, card.uid);
  printLine(3, F("Loai gui co dinh"));
  successSignal();
}

void confirmExit() {
  closeBarriers();
  if (pendingCardIndex < 0 || pendingCardIndex >= cardCount) {
    cancelTransaction("Khong tim thay the");
    return;
  }
  CardData card;
  readCard((byte)pendingCardIndex, card);
  if (card.isParking == 0) {
    cancelTransaction("The chua gui xe");
    return;
  }
  card.isParking = 0;
  DateTime now = rtc.now();
  syncPeriodCounters(now);
  card.exitTimestamp = now.unixtime();
  saveCard((byte)pendingCardIndex, card);
  appendHistory((byte)pendingCardIndex, card.entryTimestamp, card.exitTimestamp);

  if (currentVehicles > 0) currentVehicles--;
  totalExits++;
  dayExits++;
  monthExits++;
  yearExits++;
  saveYearStats();
  saveHeader();

  sendCameraEvent(false, card.uid, card.exitTimestamp);

  pendingAction = ACTION_NONE;
  pendingCardIndex = -1;
  pendingUID[0] = '\0';
  printLine(1, F("LAY XE THANH CONG!"));
  printUidCategory(2, card.uid);
  printLine(3, F("Loai gui co dinh"));
  successSignal();
}

void cancelTransaction(const char *message) {
  closeBarriers();
  pendingAction = ACTION_NONE;
  pendingCardIndex = -1;
  pendingUID[0] = '\0';
  printLine(1, message);
  printLine(2, F("Giao dich khong doi"));
  printLine(3, F("Moi quet lai the"));
  errorSignal();
}

void successSignal() {
  digitalWrite(LED_GREEN, HIGH);
  digitalWrite(LED_RED, LOW);
  tone(BUZZER, 1800, 250);
  delay(300);
  digitalWrite(LED_GREEN, LOW);
}

void errorSignal() {
  digitalWrite(LED_RED, HIGH);
  digitalWrite(LED_GREEN, LOW);
  tone(BUZZER, 500, 500);
  delay(550);
  digitalWrite(LED_RED, LOW);
}
