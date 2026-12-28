use super::network::HEIGHT;

const RADIUS: usize = 7;
const CONTRAST: i32 = 12;
const MARK_HEIGHT: std::ops::RangeInclusive<usize> = 4..=26;
const BEST_HEIGHT: f32 = 18.0;
const MAX_LINES: usize = 400;
const MAX_PIXELS: usize = 6_000_000;

pub struct Gray {
    pub width: usize,
    pub height: usize,
    pub pixels: Vec<u8>,
}

impl Gray {
    fn half(&self) -> Self {
        let (width, height) = (self.width / 2, self.height / 2);
        let mut pixels = Vec::with_capacity(width * height);
        for y in 0..height {
            let top = &self.pixels[y * 2 * self.width..][..width * 2];
            let bottom = &self.pixels[(y * 2 + 1) * self.width..][..width * 2];
            for (a, b) in top.as_chunks::<2>().0.iter().zip(bottom.as_chunks::<2>().0) {
                let sum = [a[0], a[1], b[0], b[1]].map(u16::from).iter().sum::<u16>();
                pixels.push(((sum + 2) / 4) as u8);
            }
        }
        Self {
            width,
            height,
            pixels,
        }
    }

    fn at(&self, x: f32, y: f32) -> f32 {
        let x = x.clamp(0.0, (self.width - 1) as f32);
        let y = y.clamp(0.0, (self.height - 1) as f32);
        let (left, top) = (x as usize, y as usize);
        let (right, bottom) = (
            (left + 1).min(self.width - 1),
            (top + 1).min(self.height - 1),
        );
        let pixel = |x: usize, y: usize| f32::from(self.pixels[y * self.width + x]);
        let (along, down) = (x - left as f32, y - top as f32);
        let upper = pixel(left, top) * (1.0 - along) + pixel(right, top) * along;
        let lower = pixel(left, bottom) * (1.0 - along) + pixel(right, bottom) * along;
        upper * (1.0 - down) + lower * down
    }
}

pub fn scales(mut image: Gray) -> Vec<Gray> {
    while image.width * image.height > MAX_PIXELS && image.width.min(image.height) > 1 {
        image = image.half();
    }
    let mut scales = vec![image];
    while let Some(last) = scales.last()
        && last.width.min(last.height) >= 32
    {
        scales.push(last.half());
    }
    scales
}

#[derive(Clone, Copy)]
struct Mark {
    left: usize,
    right: usize,
    top: usize,
    bottom: usize,
}

impl Mark {
    fn height(&self) -> usize {
        self.bottom - self.top
    }

    fn width(&self) -> usize {
        self.right - self.left
    }
}

#[derive(Debug, Clone)]
pub struct Line {
    pub scale: usize,
    pub bright: bool,
    pub left: f32,
    pub right: f32,
    pub top: f32,
    pub bottom: f32,
    pub slope: f32,
}

impl Line {
    pub fn bounds(&self) -> [f32; 4] {
        let drop = self.slope * (self.right - self.left);
        let size = (1 << self.scale) as f32;
        [
            self.left * size,
            (self.top + drop / 2.0) * size,
            self.right * size,
            (self.bottom + drop / 2.0) * size,
        ]
    }

    pub fn covers(&self, other: &Self) -> bool {
        let ([l1, t1, r1, b1], [l2, t2, r2, b2]) = (self.bounds(), other.bounds());
        let shared = (r1.min(r2) - l1.max(l2)).max(0.0) * (b1.min(b2) - t1.max(t2)).max(0.0);
        shared > 0.6 * (r2 - l2) * (b2 - t2)
    }

    pub fn cut_out(&self, scales: &[Gray]) -> Vec<f32> {
        let mut scale = self.scale;
        let mut size = 1.0;
        while scale > 0 && (self.bottom - self.top) * size < 20.0 {
            scale -= 1;
            size *= 2.0;
        }
        let image = &scales[scale];
        let pad = (self.bottom - self.top) / 6.0;
        let tall = self.bottom - self.top + 2.0 * pad;
        let step = tall / HEIGHT as f32;
        let columns = (((self.right - self.left + 2.0 * pad) / step) as usize).max(8);
        let mut pixels = Vec::with_capacity(columns * HEIGHT);
        for row in 0..HEIGHT {
            for column in 0..columns {
                let across = (column as f32 + 0.5) * step - pad;
                let x = self.left + across;
                let y = self.top - pad + (row as f32 + 0.5) * step + self.slope * across;
                let value = image.at(x * size - 0.5, y * size - 0.5);
                pixels.push(if self.bright { value } else { 255.0 - value });
            }
        }
        let count = pixels.len() as f32;
        let mean = pixels.iter().sum::<f32>() / count;
        let variance = pixels.iter().map(|v| (v - mean) * (v - mean)).sum::<f32>() / count;
        let scale = 1.0 / (variance.sqrt() + 4.0);
        for value in &mut pixels {
            *value = (*value - mean) * scale;
        }
        pixels
    }
}

pub fn find_lines(scales: &[Gray]) -> Vec<Line> {
    let mut lines = Vec::new();
    for (scale, image) in scales.iter().enumerate() {
        let difference = stand_out(image);
        for bright in [true, false] {
            let marks = find_marks(image.width, &difference, bright);
            group(marks, |marks| lines.extend(fit(marks, scale, bright)));
        }
    }
    let length = |line: &Line| (line.right - line.left) / (line.bottom - line.top);
    lines.sort_by(|a, b| length(b).total_cmp(&length(a)));
    lines.truncate(MAX_LINES);
    let distance = |line: &Line| ((line.bottom - line.top) / BEST_HEIGHT).ln().abs();
    lines.sort_by(|a, b| distance(a).total_cmp(&distance(b)));
    let mut kept: Vec<Line> = Vec::new();
    for line in lines {
        let same =
            |other: &Line| other.bright == line.bright && other.covers(&line) && line.covers(other);
        if !kept.iter().any(same) {
            kept.push(line);
        }
    }
    kept
}

fn stand_out(image: &Gray) -> Vec<i16> {
    let (width, height) = (image.width, image.height);
    let mut difference = Vec::with_capacity(width * height);
    let mut sums = vec![0u32; width];
    let row = |y: usize| &image.pixels[y * width..][..width];
    for y in 0..RADIUS.min(height) {
        sums.iter_mut()
            .zip(row(y))
            .for_each(|(sum, &v)| *sum += u32::from(v));
    }
    for y in 0..height {
        if y + RADIUS < height {
            let added = row(y + RADIUS);
            sums.iter_mut()
                .zip(added)
                .for_each(|(sum, &v)| *sum += u32::from(v));
        }
        if y > RADIUS {
            let removed = row(y - RADIUS - 1);
            sums.iter_mut()
                .zip(removed)
                .for_each(|(sum, &v)| *sum -= u32::from(v));
        }
        let rows = (y + RADIUS + 1).min(height) - y.saturating_sub(RADIUS);
        let mut sum: u32 = sums[..RADIUS.min(width)].iter().sum();
        for (x, &value) in row(y).iter().enumerate() {
            if x + RADIUS < width {
                sum += sums[x + RADIUS];
            }
            if x > RADIUS {
                sum -= sums[x - RADIUS - 1];
            }
            let columns = (x + RADIUS + 1).min(width) - x.saturating_sub(RADIUS);
            let mean = sum / (rows * columns) as u32;
            difference.push(i16::from(value) - mean as i16);
        }
    }
    difference
}

fn root(parents: &mut [usize], mut index: usize) -> usize {
    while parents[index] != index {
        parents[index] = parents[parents[index]];
        index = parents[index];
    }
    index
}

fn find_marks(width: usize, difference: &[i16], bright: bool) -> Vec<Mark> {
    struct Run {
        start: usize,
        end: usize,
    }
    let mut runs: Vec<Run> = Vec::new();
    let mut marks: Vec<(Mark, usize)> = Vec::new();
    let mut parents: Vec<usize> = Vec::new();
    let mut above = 0..0;
    for (y, row) in difference.chunks_exact(width).enumerate() {
        let first = runs.len();
        let mut candidate = above.start;
        let mut x = 0;
        while x < width {
            let stands_out = |value: i16| {
                let value = i32::from(value);
                if bright {
                    value > CONTRAST
                } else {
                    value < -CONTRAST
                }
            };
            let Some(offset) = row[x..].iter().position(|&value| stands_out(value)) else {
                break;
            };
            let start = x + offset;
            let length = row[start..].iter().position(|&value| !stands_out(value));
            let end = length.map_or(width, |length| start + length);
            x = end;

            let index = runs.len();
            runs.push(Run { start, end });
            parents.push(index);
            let mark = Mark {
                left: start,
                right: end,
                top: y,
                bottom: y + 1,
            };
            marks.push((mark, end - start));
            while candidate < above.end && runs[candidate].end < start {
                candidate += 1;
            }
            let mut touching = candidate;
            while touching < above.end && runs[touching].start <= end {
                let (a, b) = (root(&mut parents, touching), root(&mut parents, index));
                if a != b {
                    let (other, area) = marks[b];
                    let (mark, total) = &mut marks[a];
                    mark.left = mark.left.min(other.left);
                    mark.right = mark.right.max(other.right);
                    mark.top = mark.top.min(other.top);
                    mark.bottom = mark.bottom.max(other.bottom);
                    *total += area;
                    parents[b] = a;
                }
                touching += 1;
            }
        }
        above = first..runs.len();
    }
    (0..marks.len())
        .filter(|&index| parents[index] == index)
        .map(|index| marks[index])
        .filter(|(mark, area)| {
            MARK_HEIGHT.contains(&mark.height()) && mark.width() <= mark.height() * 20 && *area >= 6
        })
        .map(|(mark, _)| mark)
        .collect()
}

fn group(mut marks: Vec<Mark>, mut found: impl FnMut(&[Mark])) {
    marks.sort_unstable_by_key(|mark| mark.left);
    let mut parents: Vec<usize> = (0..marks.len()).collect();
    let bucket = MARK_HEIGHT.end() + 1;
    let rows = marks
        .iter()
        .map(|mark| mark.bottom / bucket + 2)
        .max()
        .unwrap_or(0);
    let mut recent: Vec<Vec<usize>> = vec![Vec::new(); rows];
    for (index, mark) in marks.iter().enumerate() {
        let row = mark.top / bucket;
        for nearby in &mut recent[row.saturating_sub(1)..=row + 1] {
            let reach = MARK_HEIGHT.end() * 5 / 4;
            nearby.retain(|&other| marks[other].right + reach >= mark.left);
            for &other in nearby.iter() {
                if belong_together(&marks[other], mark) {
                    let (a, b) = (root(&mut parents, other), root(&mut parents, index));
                    parents[b] = a;
                }
            }
        }
        recent[row].push(index);
    }
    let mut lines: Vec<Vec<Mark>> = vec![Vec::new(); marks.len()];
    for (index, mark) in marks.iter().enumerate() {
        lines[root(&mut parents, index)].push(*mark);
    }
    lines
        .iter()
        .filter(|line| !line.is_empty())
        .for_each(|line| found(line));
}

fn belong_together(left: &Mark, right: &Mark) -> bool {
    let (small, large) = (
        left.height().min(right.height()),
        left.height().max(right.height()),
    );
    let gap = right.left.saturating_sub(left.right);
    let shared = left
        .bottom
        .min(right.bottom)
        .saturating_sub(left.top.max(right.top));
    gap * 4 <= large * 5 && large * 2 <= small * 5 && shared * 2 > small
}

fn fit(marks: &[Mark], scale: usize, bright: bool) -> Option<Line> {
    let left = marks.iter().map(|mark| mark.left).min()?;
    let right = marks.iter().map(|mark| mark.right).max()?;
    let tallest = marks.iter().map(Mark::height).max()?;
    if (right - left) * 5 < tallest * 6 || tallest < 6 {
        return None;
    }
    let mut slopes = Vec::new();
    if marks.len() >= 4 {
        let step = marks.len().div_ceil(60);
        let some: Vec<&Mark> = marks.iter().step_by(step).collect();
        for (index, a) in some.iter().enumerate() {
            for b in &some[index + 1..] {
                let across = (b.left + b.right) as f32 / 2.0 - (a.left + a.right) as f32 / 2.0;
                if across > tallest as f32 * 2.0 {
                    slopes.push((b.bottom as f32 - a.bottom as f32) / across);
                }
            }
        }
    }
    let middle = slopes.len() / 2;
    let slope = if slopes.is_empty() {
        0.0
    } else {
        *slopes.select_nth_unstable_by(middle, f32::total_cmp).1
    };
    let drop = |mark: &Mark| slope * ((mark.left + mark.right) as f32 / 2.0 - left as f32);
    let edges =
        |edge: fn(&Mark) -> usize| marks.iter().map(move |mark| edge(mark) as f32 - drop(mark));
    Some(Line {
        scale,
        bright,
        left: left as f32,
        right: right as f32,
        top: edges(|mark| mark.top).fold(f32::INFINITY, f32::min),
        bottom: edges(|mark| mark.bottom).fold(f32::NEG_INFINITY, f32::max),
        slope,
    })
}
