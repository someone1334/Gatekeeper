pub const HEIGHT: usize = 32;

const CHARACTERS: usize = 97;

const COLUMNS_AT_ONCE: usize = 16;

struct Layer {
    channels: usize,
    height: usize,
    width: usize,
    values: Vec<f32>,
}

struct Weights {
    weights: Vec<f32>,
    biases: Vec<f32>,
}

struct Depthwise {
    kernel: (usize, usize),
    row_stride: usize,
    weights: Weights,
}

struct Pointwise {
    outputs: usize,
    weights: Weights,
}

pub struct Network {
    first: Weights,
    shrink: Vec<(Depthwise, Pointwise)>,
    collapse: Pointwise,
    context: Vec<(Depthwise, Pointwise)>,
    classify: Pointwise,
}

pub struct Reading {
    pub text: String,
    pub confidence: f32,
}

struct Loader<'a>(&'a [u8]);

impl Loader<'_> {
    fn floats(&mut self, count: usize) -> Vec<f32> {
        let (values, rest) = self.0.split_at(count * 4);
        self.0 = rest;
        values
            .as_chunks()
            .0
            .iter()
            .map(|bytes| f32::from_le_bytes(*bytes))
            .collect()
    }

    fn weights(&mut self, count: usize, outputs: usize) -> Weights {
        Weights {
            weights: self.floats(count),
            biases: self.floats(outputs),
        }
    }

    fn depthwise(
        &mut self,
        channels: usize,
        kernel: (usize, usize),
        row_stride: usize,
    ) -> Depthwise {
        Depthwise {
            kernel,
            row_stride,
            weights: self.weights(channels * kernel.0 * kernel.1, channels),
        }
    }

    fn pointwise(&mut self, inputs: usize, outputs: usize) -> Pointwise {
        Pointwise {
            outputs,
            weights: self.weights(inputs * outputs, outputs),
        }
    }
}

impl Network {
    pub fn new() -> Self {
        let mut loader = Loader(include_bytes!("weights.bin"));
        let network = Self {
            first: loader.weights(16 * 9, 16),
            shrink: [(16, 48, 1), (48, 80, 2), (80, 112, 2)]
                .map(|(inputs, outputs, row_stride)| {
                    (
                        loader.depthwise(inputs, (3, 3), row_stride),
                        loader.pointwise(inputs, outputs),
                    )
                })
                .into(),
            collapse: loader.pointwise(112 * 4, 176),
            context: (0..4)
                .map(|_| (loader.depthwise(176, (1, 9), 1), loader.pointwise(176, 176)))
                .collect(),
            classify: loader.pointwise(176, CHARACTERS + 1),
        };
        assert!(loader.0.is_empty(), "weights.bin doesn't match the network");
        network
    }

    pub fn read(&self, pixels: &[f32]) -> Reading {
        let scores = self.scores(pixels);
        let mut text = String::new();
        let mut previous = 0;
        let mut certainty = 0.0;
        let mut characters = 0;
        for column in 0..scores.width {
            let score = |class: usize| scores.values[class * scores.width + column];
            let best = (0..scores.channels)
                .max_by(|&a, &b| score(a).total_cmp(&score(b)))
                .unwrap_or(0);
            if best != previous && best != 0 {
                text.push(character(best));
                let total: f32 = (0..scores.channels)
                    .map(|class| (score(class) - score(best)).exp())
                    .sum();
                certainty += 1.0 / total;
                characters += 1;
            }
            previous = best;
        }
        Reading {
            text,
            confidence: certainty / characters.max(1) as f32,
        }
    }

    fn scores(&self, pixels: &[f32]) -> Layer {
        let mut layer = self.first(pixels);
        for (depthwise, pointwise) in &self.shrink {
            layer = pointwise.apply(&depthwise.apply(&layer), true);
        }
        layer.channels *= layer.height;
        layer.height = 1;
        layer = self.collapse.apply(&layer, true);
        for (depthwise, pointwise) in &self.context {
            let change = pointwise.apply(&depthwise.apply(&layer), true);
            for (value, change) in layer.values.iter_mut().zip(&change.values) {
                *value += change;
            }
        }
        self.classify.apply(&layer, false)
    }

    fn first(&self, pixels: &[f32]) -> Layer {
        let input_width = pixels.len() / HEIGHT;
        let (height, width) = (HEIGHT / 2, input_width.div_ceil(2));
        let stride = input_width + 3;
        let mut padded = vec![0.0; stride * (HEIGHT + 2)];
        for (row, line) in pixels.chunks_exact(input_width).enumerate() {
            padded[(row + 1) * stride + 1..][..input_width].copy_from_slice(line);
        }
        let mut values = Vec::with_capacity(16 * height * width);
        for (weights, bias) in self
            .first
            .weights
            .as_chunks::<9>()
            .0
            .iter()
            .zip(&self.first.biases)
        {
            for y in 0..height {
                for x in 0..width {
                    let mut sum = *bias;
                    for (row, weights) in weights.as_chunks::<3>().0.iter().enumerate() {
                        let near = &padded[(y * 2 + row) * stride + x * 2..][..3];
                        sum += near.iter().zip(weights).map(|(a, b)| a * b).sum::<f32>();
                    }
                    values.push(sum.max(0.0));
                }
            }
        }
        Layer {
            channels: 16,
            height,
            width,
            values,
        }
    }
}

impl Depthwise {
    fn apply(&self, input: &Layer) -> Layer {
        let (rows, columns) = self.kernel;
        let (width, height) = (input.width, input.height.div_ceil(self.row_stride));
        let stride = width + columns - 1;
        let mut padded = vec![0.0; stride * (input.height + rows - 1)];
        let mut values = vec![0.0; input.channels * height * width];
        for (channel, output) in values.chunks_exact_mut(height * width).enumerate() {
            let source = &input.values[channel * input.height * width..][..input.height * width];
            for (row, line) in source.chunks_exact(width).enumerate() {
                padded[(row + rows / 2) * stride + columns / 2..][..width].copy_from_slice(line);
            }
            let weights = &self.weights.weights[channel * rows * columns..][..rows * columns];
            for (y, output) in output.chunks_exact_mut(width).enumerate() {
                output.fill(self.weights.biases[channel]);
                for (index, &weight) in weights.iter().enumerate() {
                    let start = (y * self.row_stride + index / columns) * stride + index % columns;
                    for (value, near) in output.iter_mut().zip(&padded[start..][..width]) {
                        *value = multiply_add(*near, weight, *value);
                    }
                }
                for value in output {
                    *value = value.max(0.0);
                }
            }
        }
        Layer {
            channels: input.channels,
            height,
            width,
            values,
        }
    }
}

impl Pointwise {
    fn apply(&self, input: &Layer, drop_negative: bool) -> Layer {
        let size = input.height * input.width;
        let inputs = input.channels;
        let mut values = vec![0.0; self.outputs * size];
        let mut block = vec![[0.0; COLUMNS_AT_ONCE]; inputs];
        for start in (0..size).step_by(COLUMNS_AT_ONCE) {
            let count = COLUMNS_AT_ONCE.min(size - start);
            for (target, channel) in block.iter_mut().zip(input.values.chunks_exact(size)) {
                target[..count].copy_from_slice(&channel[start..start + count]);
            }
            let groups = self.weights.weights.chunks(inputs * 4);
            for (group, weights) in groups.enumerate() {
                let sums = if weights.len() == inputs * 4 {
                    multiply::<4>(&block, weights)
                } else {
                    let mut sums = [[0.0; COLUMNS_AT_ONCE]; 4];
                    for (sum, weights) in sums.iter_mut().zip(weights.chunks_exact(inputs)) {
                        [*sum] = multiply::<1>(&block, weights);
                    }
                    sums
                };
                let outputs = group * 4..self.outputs.min(group * 4 + 4);
                for (output, sums) in outputs.zip(&sums) {
                    let bias = self.weights.biases[output];
                    let target = &mut values[output * size + start..][..count];
                    for (value, sum) in target.iter_mut().zip(sums) {
                        *value = sum + bias;
                        if drop_negative {
                            *value = value.max(0.0);
                        }
                    }
                }
            }
        }
        Layer {
            channels: self.outputs,
            height: input.height,
            width: input.width,
            values,
        }
    }
}

#[inline(always)]
fn multiply<const OUTPUTS: usize>(
    block: &[[f32; COLUMNS_AT_ONCE]],
    weights: &[f32],
) -> [[f32; COLUMNS_AT_ONCE]; OUTPUTS] {
    let mut sums = [[0.0; COLUMNS_AT_ONCE]; OUTPUTS];
    let rows: [&[f32]; OUTPUTS] =
        std::array::from_fn(|output| &weights[output * block.len()..][..block.len()]);
    for (index, values) in block.iter().enumerate() {
        for (sum, row) in sums.iter_mut().zip(rows) {
            let weight = row[index];
            for (sum, value) in sum.iter_mut().zip(values) {
                *sum = multiply_add(*value, weight, *sum);
            }
        }
    }
    sums
}

#[inline(always)]
fn multiply_add(a: f32, b: f32, c: f32) -> f32 {
    if cfg!(any(target_arch = "aarch64", target_feature = "fma")) {
        a.mul_add(b, c)
    } else {
        a * b + c
    }
}

fn character(class: usize) -> char {
    match class {
        96 => '£',
        97 => '€',
        _ => char::from(class as u8 + 31),
    }
}
