#ifndef _cameraspecific_internals_h_
#define _cameraspecific_internals_h_

/*
 * Canon EOS 2000D / 1500D / Rebel T7
 * Target firmware: 1.1.0
 *
 * Only firmware-independent physical properties are listed here.
 * Do not select task layouts, heap layouts or stubs to make a build pass.
 */

/* The EOS 2000D/T7 is a DIGIC IV+ body. */
#define CONFIG_DIGIC_IV

/* Physical camera capabilities. */
#define CONFIG_LIVEVIEW
#define CONFIG_MOVIE
#define CONFIG_4_3_SCREEN

/*
 * Deliberately NOT enabled yet:
 *
 * CONFIG_PROP_REQUEST_CHANGE
 * CONFIG_NEW_DRYOS_TASK_HOOKS
 * CONFIG_TASK_STRUCT_V*
 * CONFIG_TASK_ATTR_STRUCT_V*
 * CONFIG_MALLOC_STRUCT_V*
 */

#endif
