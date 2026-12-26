const FIRST = 'Bossy Brave Cheeky Chilly Chunky Cosmic Crispy Dapper Dizzy Dramatic Fancy Feral Fizzy Funky Glitter Groovy Grumpy Jazzy Jolly Lucky Midnight Mighty Nosy Plucky Rowdy Salty Sassy Shiny Sleepy Smug Sneaky Soggy Spicy Tipsy Turbo Velvet Wild Wobbly Zesty Zippy'.split(' ')
const LAST = 'Badger Bagel Biscuit Burrito Cactus Capybara Dumpling Ferret Gecko Goblin Goose Gremlin Hamster Iguana Koala Lemur Llama Lobster Meerkat Moose Muffin Nacho Narwhal Noodle Ostrich Otter Panda Pickle Pigeon Possum Puffin Raccoon Teapot Toaster Turnip Waffle Walrus Wizard Wombat Yeti'.split(' ')

export const NAME_LENGTH = 16
const pick = (words: string[]) => words[Math.floor(Math.random() * words.length)]

export function randomName(): string {
  const name = `${pick(FIRST)} ${pick(LAST)}`
  return name.length <= NAME_LENGTH ? name : randomName()
}
