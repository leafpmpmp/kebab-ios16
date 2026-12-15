// kebab hj-0027: Metal's answers for MTLTextureLayout block copies of ASTC 4x4 textures (macOS, Apple GPU).
//
// usage: apple-probe WIDTH HEIGHT CASE      (one case a process: an assert in Metal must not stop the others)
//
// The device's layout for an ASTC_4x4_LDR 2D texture (newTextureLayoutWithDescriptor:isHeapOrBufferBacked:, the SPI Quartz
// Core uses on iOS) is filled through copyFromLinearBytes:... with the case's arguments, from linear blocks whose every block
// is a void-extent block of its own colour. Then the memory is read three ways:
//   mem  the layout's own copyFromTextureMemory:... of the whole texture, exact arguments, block by block;
//   dec  those blocks in a texture of their own (replaceRegion), decoded by a compute kernel, texel by texel (expected colour,
//        opaque magenta, other): what a sampler would read. (macOS's AGX device answers newTextureWithBytesNoCopy: by
//        forwarding it to a device without it, an unrecognized selector, so the layout's memory itself is not sampled.)
// One line: "W H CASE copy=ok|exception:NAME mem=E/Z/O dec=E/M/O" (expected, zero or magenta, other).
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdlib.h>
#include <string.h>

@interface NSObject (KebabLayout)
- (NSUInteger)size;
- (NSUInteger)alignment;
- (MTLSize)copyGranularity;
- (void)initializeTextureMemory:(void *)memory;
- (void)finalizeTextureMemory:(void *)memory;
- (void)copyFromLinearBytes:(const void *)bytes linearOffset:(NSUInteger)offset linearBytesPerRow:(NSUInteger)row
        linearBytesPerImage:(NSUInteger)image toTextureMemory:(void *)memory textureSlice:(NSUInteger)slice
               textureLevel:(NSUInteger)level textureRegion:(MTLRegion)region;
- (void)copyFromTextureMemory:(const void *)memory textureSlice:(NSUInteger)slice textureLevel:(NSUInteger)level
                textureRegion:(MTLRegion)region toLinearBytes:(void *)bytes linearOffset:(NSUInteger)offset
            linearBytesPerRow:(NSUInteger)row linearBytesPerImage:(NSUInteger)image;
- (id)newTextureLayoutWithDescriptor:(MTLTextureDescriptor *)d isHeapOrBufferBacked:(BOOL)backed;
@end

// A void-extent LDR block of one colour: the marker, no extent, then R, G, B, A as UNORM16 (8-bit codes times 257, so a decode
// to 8 bits gives the codes back exactly).
static void colourOf(uint64_t bx, uint64_t by, uint8_t rgba[4]) {
    rgba[0] = (uint8_t)(bx * 7 + by * 3);
    rgba[1] = (uint8_t)(bx * 5 + by * 11);
    rgba[2] = 0x80;
    rgba[3] = 0xff;
}
static void blockOf(uint64_t bx, uint64_t by, uint8_t out[16]) {
    static const uint8_t head[8] = {0xfc, 0xfd, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
    uint8_t c[4];
    colourOf(bx, by, c);
    memcpy(out, head, 8);
    for (int i = 0; i < 4; i++) {
        uint16_t v = (uint16_t)(c[i] * 257);
        out[8 + 2 * i] = (uint8_t)v;
        out[9 + 2 * i] = (uint8_t)(v >> 8);
    }
}
static int isZero(const uint8_t *b) {
    for (int i = 0; i < 16; i++) if (b[i]) return 0;
    return 1;
}

// Counts of blocks as expected, all zeros, other, over a tight block-row copy of the texture.
static void countBlocks(const uint8_t *rows, uint64_t across, uint64_t down, uint64_t counts[3]) {
    counts[0] = counts[1] = counts[2] = 0;
    for (uint64_t by = 0; by < down; by++)
        for (uint64_t bx = 0; bx < across; bx++) {
            uint8_t want[16];
            blockOf(bx, by, want);
            const uint8_t *got = rows + (by * across + bx) * 16;
            counts[memcmp(got, want, 16) == 0 ? 0 : isZero(got) ? 1 : 2]++;
        }
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 4) { fprintf(stderr, "usage: apple-probe WIDTH HEIGHT CASE\n"); return 2; }
        const uint64_t W = strtoull(argv[1], NULL, 10), H = strtoull(argv[2], NULL, 10);
        const char *name = argv[3];
        const uint64_t across = (W + 3) / 4, down = (H + 3) / 4, tight = across * 16;
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatASTC_4x4_LDR
                                                                                     width:W height:H mipmapped:NO];
        d.usage = MTLTextureUsageShaderRead;
        d.storageMode = MTLStorageModeShared;
        id layout = [(id)device newTextureLayoutWithDescriptor:d isHeapOrBufferBacked:NO];
        if (!layout) { printf("%llu %llu %s layout=nil\n", W, H, name); return 1; }
        const NSUInteger size = [layout size], alignment = [layout alignment];
        const NSUInteger page = (NSUInteger)getpagesize(), length = (size + page - 1) / page * page;
        void *memory = NULL;
        if (posix_memalign(&memory, alignment > page ? alignment : page, length)) return 1;
        memset(memory, 0xa5, length);   // not zeros: what initializeTextureMemory leaves shows
        if ([layout respondsToSelector:@selector(initializeTextureMemory:)]) [layout initializeTextureMemory:memory];

        // The case's arguments. The linear source holds every block of the texture, at `offset`, rows `row` apart.
        uint64_t row = tight, offset = 0, image = tight * down;
        MTLRegion regions[2] = {MTLRegionMake2D(0, 0, W, H)};
        int count = 1;
        if (!strcmp(name, "exact")) {
        } else if (!strcmp(name, "image-floor")) {
            image = tight * (H / 4);
        } else if (!strcmp(name, "image-minus-row")) {
            image = tight * (down - 1);
        } else if (!strcmp(name, "image-zero")) {
            image = 0;
        } else if (!strcmp(name, "region-blocks-up")) {
            regions[0] = MTLRegionMake2D(0, 0, across * 4, down * 4);
        } else if (!strcmp(name, "region-past")) {
            regions[0] = MTLRegionMake2D(0, 0, across * 4 + 4, down * 4 + 4);
        } else if (!strcmp(name, "region-short")) {
            regions[0] = MTLRegionMake2D(0, 0, W - 2, H);
        } else if (!strcmp(name, "origin-odd")) {
            regions[0] = MTLRegionMake2D(2, 0, W - 2, H);
        } else if (!strcmp(name, "region-in-blocks")) {
            regions[0] = MTLRegionMake2D(0, 0, across, down);
        } else if (!strcmp(name, "row-padded")) {
            row = tight + 64;
            image = row * down;
        } else if (!strcmp(name, "offset")) {
            offset = 4096;
        } else if (!strcmp(name, "halves")) {
            const uint64_t top = down / 2 * 4;
            regions[0] = MTLRegionMake2D(0, 0, W, top);
            regions[1] = MTLRegionMake2D(0, top, W, H - top);
            count = 2;
        } else {
            fprintf(stderr, "unknown case %s\n", name);
            return 2;
        }
        uint8_t *linear = calloc(1, offset + row * down + 64);
        for (uint64_t by = 0; by < down; by++)
            for (uint64_t bx = 0; bx < across; bx++) blockOf(bx, by, linear + offset + by * row + bx * 16);

        const char *copy = "ok";
        char why[160] = "";
        @try {
            for (int i = 0; i < count; i++) {
                // A region's bytes start where its first block lies in the linear rows.
                const uint64_t at = offset + regions[i].origin.y / 4 * row + regions[i].origin.x / 4 * 16;
                [layout copyFromLinearBytes:linear linearOffset:at linearBytesPerRow:row linearBytesPerImage:image
                            toTextureMemory:memory textureSlice:0 textureLevel:0 textureRegion:regions[i]];
            }
        } @catch (NSException *e) {
            snprintf(why, sizeof why, "exception:%s", e.name.UTF8String);
            copy = why;
        }
        [layout finalizeTextureMemory:memory];

        uint64_t mem[3], dec[3] = {0, 0, 0};
        uint8_t *back = calloc(1, tight * down);
        [layout copyFromTextureMemory:memory textureSlice:0 textureLevel:0 textureRegion:MTLRegionMake2D(0, 0, W, H)
                        toLinearBytes:back linearOffset:0 linearBytesPerRow:tight linearBytesPerImage:tight * down];
        countBlocks(back, across, down, mem);

        id<MTLTexture> texture = [device newTextureWithDescriptor:d];
        [texture replaceRegion:MTLRegionMake2D(0, 0, W, H) mipmapLevel:0 withBytes:back bytesPerRow:tight];

        NSError *error = nil;
        NSString *source = @"#include <metal_stdlib>\nusing namespace metal;\n"
                            "kernel void k(texture2d<float, access::read> t [[texture(0)]], device uchar4 *o [[buffer(0)]],\n"
                            "              constant uint2 &n [[buffer(1)]], uint2 g [[thread_position_in_grid]]) {\n"
                            "  if (g.x >= n.x || g.y >= n.y) return;\n"
                            "  o[g.y * n.x + g.x] = uchar4(rint(saturate(t.read(g)) * 255.0));\n}\n";
        id<MTLLibrary> library = [device newLibraryWithSource:source options:nil error:&error];
        id<MTLComputePipelineState> pipeline =
            library ? [device newComputePipelineStateWithFunction:[library newFunctionWithName:@"k"] error:&error] : nil;
        if (!pipeline) { printf("kernel: %s\n", error.localizedDescription.UTF8String); return 1; }
        id<MTLBuffer> out = [device newBufferWithLength:W * H * 4 options:MTLResourceStorageModeShared];
        const uint32_t n[2] = {(uint32_t)W, (uint32_t)H};
        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> cb = [queue commandBuffer];
        id<MTLComputeCommandEncoder> e = [cb computeCommandEncoder];
        [e setComputePipelineState:pipeline];
        [e setTexture:texture atIndex:0];
        [e setBuffer:out offset:0 atIndex:0];
        [e setBytes:n length:sizeof n atIndex:1];
        [e dispatchThreads:MTLSizeMake(W, H, 1) threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
        [e endEncoding];
        [cb commit];
        [cb waitUntilCompleted];
        const uint8_t *texels = out.contents;
        for (uint64_t y = 0; y < H; y++)
            for (uint64_t x = 0; x < W; x++) {
                const uint8_t *t = texels + (y * W + x) * 4;
                uint8_t want[4];
                colourOf(x / 4, y / 4, want);
                if (!memcmp(t, want, 4)) dec[0]++;
                else if (t[0] == 255 && t[1] == 0 && t[2] == 255 && t[3] == 255) dec[1]++;
                else dec[2]++;
            }
        printf("%llu %llu %s copy=%s mem=%llu/%llu/%llu dec=%llu/%llu/%llu size=%lu align=%lu\n", W, H, name, copy, mem[0],
               mem[1], mem[2], dec[0], dec[1], dec[2], (unsigned long)size, (unsigned long)alignment);
    }
    return 0;
}
