// kebab hj-0028: Apple's decoder's answer for each ASTC 4x4 block of BLOCKS (make-blocks.py's), written to ANSWERS.
//
// The blocks fill an ASTC_4x4_LDR texture 256 blocks wide (replaceRegion), which a compute kernel reads texel by texel
// (access::read, the same decoder a sample uses), each texel to its nearest 8-bit codes. Each block's answer is 9 bytes:
// a flags byte (bit 0: all 16 texels opaque magenta, the error colour; bit 1: all 16 texels the same), then texel (2, 2)
// and texel (0, 0), RGBA.
//
// clang -fobjc-arc -O1 -framework Metal -framework Foundation apple-blocks.m -o apple-blocks; ./apple-blocks BLOCKS ANSWERS
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) { fprintf(stderr, "usage: apple-blocks BLOCKS ANSWERS\n"); return 2; }
        NSData *blocks = [NSData dataWithContentsOfFile:@(argv[1])];
        if (!blocks || blocks.length % 16) { fprintf(stderr, "blocks: not a whole number of blocks\n"); return 2; }
        const NSUInteger count = blocks.length / 16, across = 256, down = (count + across - 1) / across;
        const NSUInteger W = across * 4, H = down * 4;
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        printf("device: %s\n", device.name.UTF8String);
        MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatASTC_4x4_LDR
                                                                                     width:W height:H mipmapped:NO];
        d.usage = MTLTextureUsageShaderRead;
        d.storageMode = MTLStorageModeShared;
        id<MTLTexture> texture = [device newTextureWithDescriptor:d];
        if (!texture) { fprintf(stderr, "no ASTC texture\n"); return 1; }
        // Padded to whole rows of blocks with zero blocks (not answered).
        NSMutableData *padded = [NSMutableData dataWithLength:across * down * 16];
        memcpy(padded.mutableBytes, blocks.bytes, blocks.length);
        [texture replaceRegion:MTLRegionMake2D(0, 0, W, H) mipmapLevel:0 withBytes:padded.bytes bytesPerRow:across * 16];

        NSError *error = nil;
        NSString *source = @"#include <metal_stdlib>\nusing namespace metal;\n"
                            "kernel void k(texture2d<float, access::read> t [[texture(0)]], device uchar4 *o [[buffer(0)]],\n"
                            "              constant uint2 &n [[buffer(1)]], uint2 g [[thread_position_in_grid]]) {\n"
                            "  if (g.x >= n.x || g.y >= n.y) return;\n"
                            "  o[g.y * n.x + g.x] = uchar4(rint(saturate(t.read(g)) * 255.0));\n}\n";
        id<MTLLibrary> library = [device newLibraryWithSource:source options:nil error:&error];
        id<MTLComputePipelineState> pipeline =
            library ? [device newComputePipelineStateWithFunction:[library newFunctionWithName:@"k"] error:&error] : nil;
        if (!pipeline) { fprintf(stderr, "kernel: %s\n", error.localizedDescription.UTF8String); return 1; }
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
        if (cb.status != MTLCommandBufferStatusCompleted) { fprintf(stderr, "command buffer: %ld\n", (long)cb.status); return 1; }

        const uint8_t *texels = out.contents;
        NSMutableData *answers = [NSMutableData dataWithLength:count * 9];
        uint8_t *a = answers.mutableBytes;
        NSUInteger errors = 0;
        for (NSUInteger b = 0; b < count; b++) {
            const NSUInteger bx = b % across, by = b / across;
            const uint8_t *first = texels + ((by * 4) * W + bx * 4) * 4;
            bool magenta = true, same = true;
            for (NSUInteger y = 0; y < 4; y++)
                for (NSUInteger x = 0; x < 4; x++) {
                    const uint8_t *t = texels + ((by * 4 + y) * W + bx * 4 + x) * 4;
                    magenta = magenta && t[0] == 255 && t[1] == 0 && t[2] == 255 && t[3] == 255;
                    same = same && !memcmp(t, first, 4);
                }
            a[b * 9] = (magenta ? 1 : 0) | (same ? 2 : 0);
            memcpy(a + b * 9 + 1, texels + ((by * 4 + 2) * W + bx * 4 + 2) * 4, 4);
            memcpy(a + b * 9 + 5, first, 4);
            errors += magenta;
        }
        if (![answers writeToFile:@(argv[2]) atomically:YES]) { fprintf(stderr, "answers: not written\n"); return 1; }
        printf("%lu blocks, %lu decoded to the error colour\n", (unsigned long)count, (unsigned long)errors);
    }
    return 0;
}
