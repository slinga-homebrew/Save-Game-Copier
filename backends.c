// Backup devices: SGC's save calls on top of libslinga
//
// main.c passes and receives saves as a BUP_HEADER followed by the save data.
// libslinga works with SAVE_METADATA and the raw save data, so this file
// converts between the two.

// libslinga.h defines MAX_SAVE_SIZE, MAX_FILENAME, MAX_SAVES, SAVES_DIRECTORY
// and UNUSED with its own values. Include it first and drop those names so
// SGC's definitions in backend.h win in this file. Use libslinga's sizes
// through SAVE_METADATA only.
#include "libslinga/libslinga.h"
#undef MAX_SAVE_SIZE
#undef MAX_FILENAME
#undef MAX_SAVES
#undef SAVES_DIRECTORY
#undef UNUSED

#include "backends.h"

// libslinga's metadata for listSaveFiles(). Too big for the stack.
static SAVE_METADATA g_SaveMetadata[MAX_SAVES] = {0};

static void copyString(char* dest, const char* src, unsigned int destSize);

// initializes libslinga
int initBackupDevices(void)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;

    result = Slinga_Init();
    if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to initialize libslinga %d!!", result);
        return -1;
    }

    return 0;
}

// returns true if the backup device is found
bool isBackupDeviceAvailable(DEVICE_TYPE deviceType)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;

    result = Slinga_IsPresent(deviceType);
    if(result != SLINGA_SUCCESS)
    {
        return false;
    }

    return true;
}

// returns true if the backup device is writeable
bool isBackupDeviceWriteable(DEVICE_TYPE deviceType)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;

    result = Slinga_IsWriteable(deviceType);
    if(result != SLINGA_SUCCESS)
    {
        return false;
    }

    return true;
}

// queries the saves on the backup device and fills out the saves array
// returns the number of saves on success, negative on failure
int listSaveFiles(DEVICE_TYPE deviceType, PSAVES saves, unsigned int numSaves)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;
    unsigned int savesFound = 0;
    unsigned int count = 0;
    unsigned int i = 0;

    if(!saves || !numSaves)
    {
        sgc_core_error("Invalid saves array!!");
        return -1;
    }

    count = numSaves;
    if(count > COUNTOF(g_SaveMetadata))
    {
        count = COUNTOF(g_SaveMetadata);
    }

    memset(g_SaveMetadata, 0, sizeof(g_SaveMetadata));

    result = Slinga_List(deviceType, 0, g_SaveMetadata, count, &savesFound);
    if(result == SLINGA_BUFFER_TOO_SMALL)
    {
        // more saves than room, show the ones we have
        savesFound = count;
    }
    else if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to list saves %d!!", result);
        return -2;
    }

    if(savesFound > count)
    {
        savesFound = count;
    }

    for(i = 0; i < savesFound; i++)
    {
        copyString(saves[i].filename, g_SaveMetadata[i].filename, sizeof(saves[i].filename));
        copyString(saves[i].name, g_SaveMetadata[i].savename, sizeof(saves[i].name));
        copyString(saves[i].comment, g_SaveMetadata[i].comment, sizeof(saves[i].comment));
        saves[i].language = g_SaveMetadata[i].language;
        saves[i].date = g_SaveMetadata[i].timestamp;
        saves[i].datasize = g_SaveMetadata[i].data_size;
        saves[i].blocksize = g_SaveMetadata[i].block_size;
    }

    return (int)savesFound;
}

// reads the specified save game from the backup device
// outBuffer receives a BUP_HEADER followed by the save data
int readSaveFile(DEVICE_TYPE deviceType, char* filename, unsigned char* outBuffer, unsigned int outSize)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;
    SAVE_METADATA metadata = {0};
    PBUP_HEADER bupHeader = NULL;
    unsigned int bytesRead = 0;

    if(!filename || !outBuffer)
    {
        sgc_core_error("Save file data buffer is NULL!!");
        return -1;
    }

    if(outSize < sizeof(BUP_HEADER))
    {
        sgc_core_error("Save file size is invalid %d!!", outSize);
        return -1;
    }

    result = Slinga_QueryFile(deviceType, 0, filename, &metadata);
    if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to query save %d!!", result);
        return -2;
    }

    if(metadata.data_size > outSize - sizeof(BUP_HEADER))
    {
        sgc_core_error("Save file is too big %d!!", metadata.data_size);
        return -2;
    }

    // ask for exactly the save's size: libslinga's SAT read
    // (internal, cartridge, Action Replay) fails on a bigger buffer
    result = Slinga_Read(deviceType, 0, filename, outBuffer + sizeof(BUP_HEADER), metadata.data_size, &bytesRead);
    if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to read save file %d!!", result);
        return -3;
    }

    // build the .BUP header
    bupHeader = (PBUP_HEADER)outBuffer;
    memset(bupHeader, 0, sizeof(BUP_HEADER));
    memcpy(bupHeader->magic, VMEM_MAGIC_STRING, VMEM_MAGIC_STRING_LEN);
    copyString((char*)bupHeader->dir.filename, metadata.savename, sizeof(bupHeader->dir.filename));
    copyString((char*)bupHeader->dir.comment, metadata.comment, sizeof(bupHeader->dir.comment));
    bupHeader->dir.language = metadata.language;
    bupHeader->dir.date = metadata.timestamp;
    bupHeader->dir.datasize = bytesRead;
    bupHeader->dir.blocksize = metadata.block_size;
    bupHeader->date = metadata.timestamp; // date is duplicated

    return 0;
}

// write the save game to the backup device
// inBuffer is a BUP_HEADER followed by the save data
// saveName is the save's name; the device picks its file name from it
int writeSaveFile(DEVICE_TYPE deviceType, char* saveName, unsigned char* inBuffer, unsigned int inSize)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;
    SAVE_METADATA metadata = {0};
    PBUP_HEADER bupHeader = NULL;
    unsigned int dataSize = 0;

    if(!saveName || !inBuffer)
    {
        sgc_core_error("Save file data buffer is NULL!!");
        return -1;
    }

    // BUP header is required
    if(inSize < sizeof(BUP_HEADER))
    {
        sgc_core_error("Invalid .BUP header");
        return -1;
    }

    bupHeader = (PBUP_HEADER)inBuffer;
    dataSize = inSize - sizeof(BUP_HEADER);

    copyString(metadata.filename, saveName, sizeof(metadata.filename));
    copyString(metadata.savename, saveName, sizeof(metadata.savename));
    copyString(metadata.comment, (char*)bupHeader->dir.comment, sizeof(bupHeader->dir.comment) + 1);
    metadata.language = bupHeader->dir.language;
    metadata.timestamp = bupHeader->dir.date;
    metadata.data_size = dataSize;
    metadata.block_size = bupHeader->dir.blocksize;

    // SGC 3.x overwrote existing saves, keep doing that
    result = Slinga_Write(deviceType, OVERWRITE_EXISTING_SAVE, saveName, &metadata, inBuffer + sizeof(BUP_HEADER), dataSize);
    if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to write save %d!!", result);
        return -2;
    }

    return 0;
}

// delete the save from the backup device
int deleteSaveFile(DEVICE_TYPE deviceType, char* filename)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;

    if(!filename)
    {
        sgc_core_error("Filename cannot be NULL");
        return -1;
    }

    result = Slinga_Delete(deviceType, 0, filename);
    if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to delete save %d!!", result);
        return -2;
    }

    return 0;
}

// format a backup device
int formatDevice(DEVICE_TYPE deviceType)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;

    result = Slinga_Format(deviceType);
    if(result != SLINGA_SUCCESS)
    {
        sgc_core_error("Failed to format device %d!!", result);
        return -3;
    }

    return 0;
}

// gets the device's name from libslinga
int getBackupDeviceName(DEVICE_TYPE deviceType, char** deviceName)
{
    SLINGA_ERROR result = SLINGA_SUCCESS;

    if(!deviceName)
    {
        return -1;
    }

    result = Slinga_GetDeviceName(deviceType, deviceName);
    if(result != SLINGA_SUCCESS)
    {
        *deviceName = NULL;
        return -1;
    }

    return 0;
}

// copies at most destSize - 1 characters and always terminates dest
// src doesn't have to be terminated if it fills destSize - 1 characters
static void copyString(char* dest, const char* src, unsigned int destSize)
{
    unsigned int i = 0;

    if(!dest || !src || !destSize)
    {
        return;
    }

    for(i = 0; i < destSize - 1 && src[i]; i++)
    {
        dest[i] = src[i];
    }

    dest[i] = '\0';
}
