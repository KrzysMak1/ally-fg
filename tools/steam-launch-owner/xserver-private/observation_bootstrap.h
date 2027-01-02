/* Explicit private bootstrap role subset. No executable launch here. */
#ifndef ALLY_OBSERVATION_BOOTSTRAP_H
#define ALLY_OBSERVATION_BOOTSTRAP_H
#include "observation_provider.h"
#define AXB_META 200
#define AXB_LISTENER 201
#define AXB_CONTROL 202
struct axb_parent { int metadata,receiver,sender; };
/* Caller independently owns/stamps listener; initializes out FDs to -1;
 * owns all returned descriptors. Never overwrites an occupied output. */
bool axb_prepare(const struct ally_listener_stamp *listener,struct axb_parent *out);
/* Explicit child entry only, AFTER exact Xtrans reopen and BEFORE notify registration. */
bool axb_child_init(int reopened_listener);
#endif
