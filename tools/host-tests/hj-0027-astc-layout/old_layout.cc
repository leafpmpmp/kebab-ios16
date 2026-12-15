// kebab hj-0027: the layout's block copy as it was before hj-0027 (houji's BlockTextureMemory.h), in a namespace of its own.
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <limits.h>
namespace oldv {
#include OLD_BLOCK_HEADER
}
bool oldBlockCopy(uint64_t W, uint64_t H, void *texture, void *linear, uint64_t offset, uint64_t row, uint64_t image,
                  const uint64_t region[6], bool toTexture) {
    oldv::native_linear::BlockLayout l;
    if (!oldv::native_linear::blockPlan(W, H, 4, 4, 16, 4096, l)) return false;
    const oldv::native_linear::Region r = {region[0], region[1], region[2], region[3], region[4], region[5]};
    return oldv::native_linear::blockCopy(l, texture, linear, offset, row, image, 0, 0, r, toTexture);
}
