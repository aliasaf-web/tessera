#ifndef TESSERA_PROC_H
#define TESSERA_PROC_H

#include <stdbool.h>

/* True when this process was started by a program with the same executable -
 * which is what the desktop's own short-lived helpers look like, since it
 * forks and then execs /proc/self/exe - and, when TESSERA_PID is set, by
 * that pid. Used by the password helper to refuse anyone else. Defence in
 * depth only: see proc.c and SECURITY.md. */
bool proc_parent_is_self(void);

#endif
