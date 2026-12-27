// A title and a thing, so a player never sounds like a team (Midnight Geese, Velvet Moose).
const FIRST = 'Admiral Agent Baron Big Captain Chef Coach Colonel Commander Count Cousin Deputy Detective DJ Doctor General Inspector Judge Lil Major Mayor MC Pilot Professor Ranger Saint Senator Sheriff'.split(' ')
const LAST = 'Badger Bagel Biscuit Burrito Cactus Capybara Dumpling Ferret Gecko Gremlin Hamster Iguana Koala Lemur Lobster Meerkat Muffin Nacho Narwhal Noodle Nugget Ostrich Otter Panda Pancake Pickle Possum Pretzel Puffin Radish Teapot Toaster Turnip Waffle Walrus Wizard Wombat Yeti'.split(' ')

export const NAME_LENGTH = 16
const pick = (words: string[]) => words[Math.floor(Math.random() * words.length)]

export function randomName(): string {
  const name = `${pick(FIRST)} ${pick(LAST)}`
  return name.length <= NAME_LENGTH ? name : randomName()
}
