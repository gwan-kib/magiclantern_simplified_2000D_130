/**
 * Camera internals for Canon EOS 2000D / Rebel T7 firmware 1.1.0
 *
 * EXPERIMENTAL ASSUMPTION-BASED PORT (first hardware test build).
 * The base text is the historical public 2000D.110 port (ccritix).
 * Task / malloc / attr layout selections follow the 2000D.130 port
 * template and the limited 1.1.0 lab observations; they are ASSUMPTIONS.
 * See docs/2000D-110/install-assumptions.md.
 */

/** No additional_version stub is used by this DryOS version. */
#define CONFIG_NO_ADDITIONAL_VERSION

/**
 * State object hooks are pieces of code that run in Canon tasks.
 */
#define CONFIG_STATE_OBJECT_HOOKS

/** This camera has a DIGIC IV (DIGIC 4+) chip. */
#define CONFIG_DIGIC_IV

/** This camera uses new-style DryOS task hooks. */
#define CONFIG_NEW_DRYOS_TASK_HOOKS

/** This camera has LiveView and can record video. */
#define CONFIG_LIVEVIEW
#define CONFIG_MOVIE

/** This camera has a 4:3 screen, 720x480. */
#define CONFIG_4_3_SCREEN

/** There is a Q menu in Play mode, with image protect, rate etc. */
#define CONFIG_Q_MENU_PLAYBACK

/** We can do bulb exposures (assumed from the historical port). */
//#define CONFIG_BULB

/** There is no LCD sensor that turns the display off. */
//~ #define CONFIG_LCD_SENSOR

/** This camera does not have a mirror lockup feature. */
//~ #define CONFIG_MLU

/** No level sensor. */
//~ #define CONFIG_ELECTRONIC_LEVEL

/** No flip-out display. */
//~ #define CONFIG_VARIANGLE_DISPLAY

/** Battery does not report exact percentage. */
//~ #define CONFIG_BATTERY_INFO

/** We can't control audio settings from ML. */
//~ #define CONFIG_AUDIO_CONTROLS

/** Playback sounds: historical port disabled this. */
#undef CONFIG_BEEP

/** This camera has trouble saving Kelvin/WBShift in movie mode. */
//#define CONFIG_WB_WORKAROUND

/** We can restore ML files after formatting the card in the camera. */
//#define CONFIG_RESTORE_AFTER_FORMAT

/** EDMAC memcpy: channels are ASSUMED (same as 1300D/2000D.130). */
//#define CONFIG_EDMAC_MEMCPY

/** We should warn the user if movie exposure is Auto. */
//#define CONFIG_MOVIE_AE_WARNING

/** We can display extra info in photo mode (not LiveView). */
//#define CONFIG_PHOTO_MODE_INFO_DISPLAY

/** FIO_RenameFile works. */
//#define CONFIG_FIO_RENAMEFILE_WORKS

/** Perfect sync using EVF_STATE. */
//#define CONFIG_EVF_STATE_SYNC

/** This camera loads ML into the AllocateMemory pool. */
//#define CONFIG_ALLOCATE_MEMORY_POOL

/** FPS override: we can change both timer A and B. */
//~ #define CONFIG_FPS_TIMER_A_ONLY

/** FPS override: Canon changes FPS registers often. */
//~ #define CONFIG_FPS_AGGRESSIVE_UPDATE

/** This camera has a mono microphone input. */
//#define CONFIG_MONO_MIC

/** This camera uses the exposure comp button to open the ML menu. */
#define CONFIG_MENU_WITH_AV

/** Raw data is disabled for the first test build. */
//~ #define CONFIG_RAW_LIVEVIEW
//#define CONFIG_RAW_PHOTO

/** Hide Canon bottom bar from DebugMsg hook. */
//~ #define CONFIG_LVAPP_HACK_DEBUGMSG

/** Use a patched LiveViewApp dialog handler to hide Canon bottom bar. */
//~ #define CONFIG_LVAPP_HACK_RELOC

/** Task/memory layout selections -- ASSUMPTIONS (see assumptions doc). */
#define CONFIG_MALLOC_STRUCT_V2
#define CONFIG_TASK_STRUCT_V2
#define CONFIG_TASK_ATTR_STRUCT_V4
