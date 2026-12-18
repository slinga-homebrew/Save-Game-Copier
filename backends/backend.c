#include "backend.h"
#include "saturn.h"
#include "actionreplay.h"
#ifdef SGC_WITH_MODE
#include "mode.h"
#endif
#ifdef SGC_WITH_SATIATOR
#include "satiator.h"
#endif
#include "serial.h"
#include "cd.h"
#include "vcd_card.h"
#include "modem.h"

// returns true if the backup device is found
bool isBackupDeviceAvailable(int backupDevice)
{
    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
            return saturnIsBackupDeviceAvailable(backupDevice);

        case ActionReplayBackup:
            return actionReplayIsBackupDeviceAvailable(backupDevice);

        case SatiatorBackup:
#ifdef SGC_WITH_SATIATOR
            return satiatorIsBackupDeviceAvailable(backupDevice);
#else
            return false;
#endif

        case MODEBackup:
#ifdef SGC_WITH_MODE
            return modeIsBackupDeviceAvailable(backupDevice);
#else
            return false;
#endif

        case CdMemoryBackup:
            return true; // always assume CD backups are available

        case VCDCardBackup:
            return vcdIsBackupDeviceAvailable(backupDevice);

        case SerialBackup:
            return serialIsBackupDeviceAvailable(backupDevice);

        case ModemBackup:
            return modemIsBackupDeviceAvailable(backupDevice);

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return false;
    }

    return false;
}

// returns true if the backup device is writeable
// TODO: each device should implement this function
bool isBackupDeviceWriteable(int backupDevice)
{
    switch(backupDevice)
    {
        // writeable
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
        case SatiatorBackup:
        case MODEBackup:
        case SerialBackup:
        case ModemBackup:
            return true;

        // non-writeable
        case CdMemoryBackup: // cd is never writeable
            return false;

        case ActionReplayBackup: // flashing AR is nontrivial, a ton of work to support
            return false;

        case VCDCardBackup:
            return false;

        case MemoryBackup:
            return false;

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return false;
    }

    return false;
}

// queries the saves on the backup device and fills out the saves array
int listSaveFiles(int backupDevice, PSAVES saves, unsigned int numSaves)
{
    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
            return saturnListSaveFiles(backupDevice, saves, numSaves);

        case ActionReplayBackup:
            return actionReplayListSaveFiles(backupDevice, saves, numSaves);

        case SatiatorBackup:
#ifdef SGC_WITH_SATIATOR
            return satiatorListSaveFiles(backupDevice, saves, numSaves);
#else
            return -1;
#endif

        case MODEBackup:
#ifdef SGC_WITH_MODE
            return modeListSaveFiles(backupDevice, saves, numSaves);
#else
            return -1;
#endif

        case CdMemoryBackup:
            return cdListSaveFiles(backupDevice, saves, numSaves);

        case VCDCardBackup:
            return vcdListSaveFiles(backupDevice, saves, numSaves);

        case SerialBackup:
            return serialListSaveFiles(backupDevice, saves, numSaves);

        case ModemBackup:
            return modemListSaveFiles(backupDevice, saves, numSaves);

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return -1;
    }

    return -1;
}

// reads the specified save game from the backup device
int readSaveFile(int backupDevice, char* filename, unsigned char* outBuffer, unsigned int outSize)
{
    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
            return saturnReadSaveFile(backupDevice, filename, outBuffer, outSize);

        case ActionReplayBackup:
            return actionReplayReadSaveFile(backupDevice, filename, outBuffer, outSize);

        case SatiatorBackup:
#ifdef SGC_WITH_SATIATOR
            return satiatorReadSaveFile(backupDevice, filename, outBuffer, outSize);
#else
            return -1;
#endif

        case MODEBackup:
#ifdef SGC_WITH_MODE
            return modeReadSaveFile(backupDevice, filename, outBuffer, outSize);
#else
            return -1;
#endif

        case CdMemoryBackup:
            return cdReadSaveFile(backupDevice, filename, outBuffer, outSize);

        case VCDCardBackup:
            return vcdReadSaveFile(backupDevice, filename, outBuffer, outSize);

        case SerialBackup:
            return serialReadSaveFile(backupDevice, filename, outBuffer, outSize);

        case ModemBackup:
            return modemReadSaveFile(backupDevice, filename, outBuffer, outSize);

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return -1;
    }

    return -1;
}

// write the save game to the backup device
int writeSaveFile(int backupDevice, char* filename, unsigned char* inBuffer, unsigned int inSize)
{
    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
            return saturnWriteSaveFile(backupDevice, filename, inBuffer, inSize);

        case SatiatorBackup:
#ifdef SGC_WITH_SATIATOR
            return satiatorWriteSaveFile(backupDevice, filename, inBuffer, inSize);
#else
            return -1;
#endif

        case MODEBackup:
#ifdef SGC_WITH_MODE
            return modeWriteSaveFile(backupDevice, filename, inBuffer, inSize);
#else
            return -1;
#endif

        case CdMemoryBackup:
            return -1;

        case VCDCardBackup:
            return -1;

        case SerialBackup:
            return serialWriteSaveFile(backupDevice, filename, inBuffer, inSize);

        case ModemBackup:
            return modemWriteSaveFile(backupDevice, filename, inBuffer, inSize);

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return -1;
    }
}

// delete the save from the backup device
int deleteSaveFile(int backupDevice, char* filename)
{
    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
            return saturnDeleteSaveFile(backupDevice, filename);

        case SatiatorBackup:
#ifdef SGC_WITH_SATIATOR
            return satiatorDeleteSaveFile(backupDevice, filename);
#else
            return -1;
#endif

        case MODEBackup:
#ifdef SGC_WITH_MODE
            return modeDeleteSaveFile(backupDevice, filename);
#else
            return -1;
#endif

        case ActionReplayBackup:
            return actionReplayDeleteSaveFile(backupDevice, filename);

        case CdMemoryBackup:
            return -1;

        case VCDCardBackup:
            return -1;

        case SerialBackup:
            return serialDeleteSaveFile(backupDevice, filename);

        case ModemBackup:
            return modemDeleteSaveFile(backupDevice, filename);

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return -1;
    }

    return -1;
}

// format a backup device
// TODO: each device should implement this function
int formatDevice(int backupDevice)
{
    bool result = false;

    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
        case JoCartridgeMemoryBackup:
        case JoExternalDeviceBackup:
            break;
        default:
        {
            sgc_core_error("Invalid device to format!!");
            return -1;
        }
    }

    result = jo_backup_mount(backupDevice);
    if(result == false)
    {
        char* deviceName = NULL;
        getBackupDeviceName(backupDevice, &deviceName);

        sgc_core_error("Failed to mount %s!!", deviceName);
        return -2;
    }

    result = jo_backup_format_device(backupDevice);
    if(result == false)
    {
        sgc_core_error("Failed to format device!!");
        return -3;
    }

    return 0;
}

// get device name from device id
int getBackupDeviceName(unsigned int backupDevice, char** deviceName)
{
    switch(backupDevice)
    {
        case JoInternalMemoryBackup:
            *deviceName = "Internal Memory";
            break;
        case JoCartridgeMemoryBackup:
            *deviceName = "Cartridge Memory";
            break;
        case JoExternalDeviceBackup:
            *deviceName = "External Device";
            break;
        case ActionReplayBackup:
            *deviceName = "Action Replay (Read-Only)";
            break;
        case SatiatorBackup:
            *deviceName = "Satiator";
            break;
        case MODEBackup:
            *deviceName = "MODE";
            break;
        case CdMemoryBackup:
            *deviceName = "CD File System";
            break;
        case MemoryBackup:
            *deviceName = "RAM";
            break;
        case VCDCardBackup:
            *deviceName = "VCD Card";
            break;
        case SerialBackup:
            *deviceName = "Serial Link";
            break;
        case ModemBackup:
            *deviceName = "Modem";
            break;

        default:
            sgc_core_error("Invalid backup device specified!! %d\n", backupDevice);
            return -1;
    }

    return 0;
}

// check if the filename ends with ".BUP"
bool isFileBUPExt(char* filename)
{
    unsigned int len = 0;
    char* ext = NULL;
    int result = 0;

    if(!filename)
    {
        sgc_core_error("Filename cannot be NULL");
        return false;
    }

    len = strlen(filename);
    if(len < sizeof(BUP_EXTENSION))
    {
        return false;
    }

    ext = &filename[len - strlen(BUP_EXTENSION)];
    result = strcmp(ext, BUP_EXTENSION);
    if(result == 0)
    {
        return true;
    }

    return false;
}

// validates the BUP header and extracts the various fields contained within
int parseBupHeaderValues(PBUP_HEADER bupHeader, unsigned int totalBupSize, char* saveName, char* saveComment, unsigned char* saveLanguage, unsigned int* saveDate, unsigned int* saveSize, unsigned short* saveBlocks)
{
    int result = 0;

    if(!bupHeader || !totalBupSize || !saveName || !saveComment || !saveLanguage || !saveDate || !saveSize || !saveBlocks)
    {
        return -1;
    }

    if(totalBupSize < BUP_HEADER_SIZE)
    {
        return -2;
    }

    result = memcmp(bupHeader->magic, VMEM_MAGIC_STRING, sizeof(bupHeader->magic));
    if(result != 0)
    {
        return -3;
    }

    if(totalBupSize != bupHeader->dir.datasize + BUP_HEADER_SIZE)
    {
       // return -4
    }

    memcpy(saveName, bupHeader->dir.filename, sizeof(bupHeader->dir.filename));
    saveName[sizeof(bupHeader->dir.filename) -1] = '\0';

    memcpy(saveComment, bupHeader->dir.comment, sizeof(bupHeader->dir.comment));
    saveComment[sizeof(bupHeader->dir.comment) -1] = '\0';

    *saveLanguage = bupHeader->dir.language;
    *saveDate = bupHeader->dir.date;
    *saveSize = bupHeader->dir.datasize;
    *saveBlocks = bupHeader->dir.blocksize;

    return 0;
}
