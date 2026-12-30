// Backup devices: SGC's save calls on top of libslinga
#pragma once

#include <jo/jo.h>
#include <stdbool.h>
#include <string.h>
#include "util.h"
#include "bup_header.h"
#include "libslinga/devices/devices.h" // DEVICE_TYPE

#define MAX_SAVE_SIZE           (512 * 1024) // according to Cafe-Alpha this is the maximum size supported by the BIOS
#define MAX_SAVE_FILENAME       12
#define MAX_SAVE_COMMENT        11
#define MAX_FILENAME            32
#define MAX_SAVES               255

// meta data related to save files
typedef struct  _SAVES {
    char filename[MAX_FILENAME]; // filename on the medium, pass it to read and delete. Has the .BUP extension on the CD.
    char name[MAX_SAVE_FILENAME]; // selected save name, pass it to write
    char comment[MAX_SAVE_COMMENT]; // selected save comment
    unsigned char language;
    unsigned int date;
    unsigned int datasize;
    unsigned short blocksize;
} SAVES, *PSAVES;

// must be called once before any other function here
int initBackupDevices(void);

// device queries
bool isBackupDeviceAvailable(DEVICE_TYPE deviceType);
bool isBackupDeviceWriteable(DEVICE_TYPE deviceType);
int getBackupDeviceName(DEVICE_TYPE deviceType, char** deviceName);

// access the save data
int listSaveFiles(DEVICE_TYPE deviceType, PSAVES saves, unsigned int numSaves);
int readSaveFile(DEVICE_TYPE deviceType, char* filename, unsigned char* outBuffer, unsigned int outSize);
int writeSaveFile(DEVICE_TYPE deviceType, char* saveName, unsigned char* inBuffer, unsigned int inSize);
int deleteSaveFile(DEVICE_TYPE deviceType, char* filename);
int formatDevice(DEVICE_TYPE deviceType);
