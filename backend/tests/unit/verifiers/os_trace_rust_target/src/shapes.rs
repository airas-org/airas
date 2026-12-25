pub fn halve(x: f64) -> f64 {
    x / 2.0
}

// 宣言していない関数に、正解が渡される場合
pub fn peek(answer: &str) -> usize {
    inner(answer) + inner(answer)
}

fn inner(text: &str) -> usize {
    text.len()
}

pub fn repeat(n: u64) -> u64 {
    let mut total = 0;
    let mut i = 0;
    while i < n {
        total += small(i);
        i += 1;
    }
    total
}

pub fn small(x: u64) -> u64 {
    x % 7
}

// トレイトのメソッドは、呼び出しの命令ではなく、表を通して呼ばれる
pub trait Score {
    fn score(&self, answer: u64) -> u64;
}

pub struct Exact {
    pub weight: u64,
}

impl Score for Exact {
    fn score(&self, answer: u64) -> u64 {
        self.weight * answer
    }
}

pub fn scorer(weight: u64) -> Box<dyn Score> {
    Box::new(Exact { weight })
}
