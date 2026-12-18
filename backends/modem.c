#include "modem.h"     // brings in jo/jo.h (and stdbool.h) first
#include <jo/modem.h>

#define CONNECT_DIAL_NUMBER          "199407"
#define CONNECT_DIAL_TIMEOUT_FRAMES  (60 * 60)  // ~60 seconds (NTSC)
#define MAX_STALLED_FRAMES           (60 * 30)  // give up if nothing goes out for ~30 seconds
#define RECV_DISCARD_SIZE            64

static bool g_modem_initialized = false;
static bool g_modem_connected = false;
static int g_modem_present = -1; // -1: not checked yet

static int connect_modem(void);

// Check if the modem interface is available
bool modemIsBackupDeviceAvailable(int backupDevice)
{
    if(backupDevice != ModemBackup)
    {
        return false;
    }

    // jo_modem_detect() blocks ~0.75s and restarts the modem (dropping any call),
    // so check once and remember the answer
    if(g_modem_connected == true)
    {
        return true;
    }

    if(g_modem_present < 0)
    {
        g_modem_present = jo_modem_detect() ? 1 : 0;
    }

    return g_modem_present == 1;
}

// List the remote saves
// TODO: this will involve having something on the other end respond
int modemListSaveFiles(int backupDevice, PSAVES fileSaves, unsigned int numSaves)
{
    UNUSED_ARG(fileSaves);
    UNUSED_ARG(numSaves);

    unsigned int count = 0;

    if(backupDevice != ModemBackup)
    {
        return -1;
    }

    //connect_modem();

    count = 0;
    
    return count;
}

// Read the save
// TODO: this will involve having something on the other end respond
int modemReadSaveFile(int backupDevice, char* filename, unsigned char* outBuffer, unsigned int outSize)
{
    UNUSED_ARG(filename);
    UNUSED_ARG(outSize);

    if(backupDevice != ModemBackup)
    {
        return -1;
    }    

    if(outBuffer == NULL || filename == NULL)
    {
        sgc_core_error("Save file data buffer is NULL!!");
        return -1;
    }

    // not implemented yet
    return -1;
}

// Write the save
int modemWriteSaveFile(int backupDevice, char* filename, unsigned char* saveData, unsigned int saveDataLen)
{   
    unsigned int bytesWritten = 0;
    int stalledFrames = 0;
    int result = 0;

    if(backupDevice != ModemBackup)
    {
        return -1;
    }
    
    result = connect_modem();
    if(result != 0)
    {
        sgc_core_error("connect: %d", result);
        return result;
    }

    if(filename == NULL)
    {
        sgc_core_error("modemWriteSaveFile: Save file data buffer is NULL!!");
        return -1;
    }

    if(saveData == NULL || saveDataLen == 0)
    {
        sgc_core_error("modemWriteSaveFile: Save file size is invalid %d!!", saveDataLen);
        return -2;
    }
    
    // jo_modem_send() only queues the data: jo_modem_update() moves it to the modem, once per frame
    while(bytesWritten < saveDataLen)
    {
        int queued = jo_modem_send(&saveData[bytesWritten], (int)(saveDataLen - bytesWritten));
        if(queued > 0)
        {
            bytesWritten += (unsigned int)queued;
            stalledFrames = 0;
        }
        else if(++stalledFrames >= MAX_STALLED_FRAMES)
        {
            sgc_core_error("modem send stalled %d", bytesWritten);
            return -3;
        }

        jo_modem_update();
        sgc_wait_vblank();

        if(jo_modem_get_status() != JO_MODEM_STATUS_CONNECTED)
        {
            g_modem_connected = false;
            sgc_core_error("modem lost %d %d", jo_modem_get_error(), bytesWritten);
            return -4;
        }
    }

    // wait for the queued bytes to go out
    stalledFrames = 0;
    while(jo_modem_send_pending() > 0)
    {
        int pending = jo_modem_send_pending();

        jo_modem_update();
        sgc_wait_vblank();

        if(jo_modem_get_status() != JO_MODEM_STATUS_CONNECTED)
        {
            g_modem_connected = false;
            sgc_core_error("modem lost %d", jo_modem_get_error());
            return -5;
        }

        if(jo_modem_send_pending() < pending)
        {
            stalledFrames = 0;
        }
        else if(++stalledFrames >= MAX_STALLED_FRAMES)
        {
            sgc_core_error("modem flush stalled %d", jo_modem_send_pending());
            return -6;
        }
    }

    return 0;
}

// Delete the save
// TODO: this will involve having something on the other end respond
int modemDeleteSaveFile(int backupDevice, char* filename)
{
    if(backupDevice != ModemBackup)
    {
        return -1;
    }

    if(filename == NULL)
    {
        sgc_core_error("Save file data buffer is NULL!!");
        return -1;
    }

    // not implemented yet
    return -1;
}

// initialize the modem link before using
static int connect_modem(void)
{
    unsigned char discard[RECV_DISCARD_SIZE];

    if(g_modem_connected == true && jo_modem_get_status() == JO_MODEM_STATUS_CONNECTED)
    {
        return 0;
    }
    g_modem_connected = false;

    if(g_modem_initialized == false)
    {
        // blocking, ~2 seconds
        if(jo_modem_init() == false)
        {
            return -1;
        }
        g_modem_initialized = true;
        g_modem_present = 1;
    }

    if(jo_modem_get_status() != JO_MODEM_STATUS_IDLE)
    {
        return -2;
    }

    // the NetLink tunnel has no real dial tone, so dial without waiting for one
    if(jo_modem_dial(CONNECT_DIAL_NUMBER, CONNECT_DIAL_TIMEOUT_FRAMES, true) == false)
    {
        return -3;
    }

    while(jo_modem_get_status() == JO_MODEM_STATUS_DIALING)
    {
        jo_modem_update();
        sgc_wait_vblank();
    }

    if(jo_modem_get_status() != JO_MODEM_STATUS_CONNECTED)
    {
        sgc_core_error("dial error: %d", jo_modem_get_error());
        return -4;
    }

    // drop anything the other side sent before we start
    while(jo_modem_recv(discard, sizeof(discard)) > 0)
    {
    }

    g_modem_connected = true;

    return 0;
}
