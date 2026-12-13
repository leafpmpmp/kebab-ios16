
// The host test's own cases (tools/host-tests/hj-0010-units), beside the patch's: Turnip's block choice at its edges
// (tu_CmdCopyBuffer2: 16 where size and offsets are all multiples of 16, else 4, else 1, one for the whole call), a fill,
// a flipped blit, and REMAINING_ARRAY_LAYERS.
#[cfg(test)]
mod host_cases {
    use super::*;

    fn copy(src_offset: u64, dst_offset: u64, size: u64) -> vk::BufferCopy {
        vk::BufferCopy { src_offset, dst_offset, size }
    }

    #[test]
    fn eight_aligned_is_four_byte_blocks() {
        assert_eq!(buffer_copy_units(&[copy(0, 0, 24)]), 6);
        assert_eq!(buffer_copy_units(&[copy(8, 0, 32)]), 8);
    }

    #[test]
    fn sixteen_aligned_is_sixteen_byte_blocks() {
        assert_eq!(buffer_copy_units(&[copy(16, 48, 32)]), 2);
        assert_eq!(buffer_copy_units(&[copy(0, 0, 8_294_400)]), 518_400);
    }

    #[test]
    fn one_unaligned_region_makes_bytes_of_all() {
        assert_eq!(buffer_copy_units(&[copy(0, 0, 32), copy(1, 0, 6)]), 38);
        assert_eq!(buffer_copy_units(&[copy(0, 0, 32), copy(4, 4, 8)]), 10);
    }

    #[test]
    fn fills_are_words() {
        assert_eq!(fill_units(1024), 256);
        assert_eq!(fill_units(vk::WHOLE_SIZE), 0);
    }

    #[test]
    fn a_flipped_blit_counts_its_span() {
        let mut blit = vk::ImageBlit::default();
        blit.dst_offsets = [vk::Offset3D { x: 10, y: 10, z: 0 }, vk::Offset3D { x: 0, y: 0, z: 1 }];
        blit.dst_subresource.layer_count = 1;
        assert_eq!(blit_units(&[blit]), 100);
    }

    #[test]
    fn remaining_layers_count_as_one() {
        let mut region = vk::BufferImageCopy::default();
        region.image_extent = vk::Extent3D { width: 1125, height: 2436, depth: 1 };
        region.image_subresource.layer_count = vk::REMAINING_ARRAY_LAYERS;
        assert_eq!(buffer_image_units(&[region]), 1125 * 2436);
    }
}
