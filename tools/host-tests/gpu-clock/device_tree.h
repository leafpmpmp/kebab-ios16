/* kebab 0088 host test: SecureDTLookupEntry() and SecureDTGetProperty() over one /chosen property */
#ifndef KEBAB_TEST_DEVICE_TREE_H
#define KEBAB_TEST_DEVICE_TREE_H
#include <stdint.h>
typedef const void *DTEntry;
enum { kError = -1, kIterationDone = 0, kSuccess = 1 };   /* xnu's values */
int SecureDTLookupEntry(DTEntry searchPoint, const char *pathName, DTEntry *foundEntry);
int SecureDTGetProperty(DTEntry entry, const char *propertyName, void const **propertyValue, unsigned int *propertySize);
#endif
